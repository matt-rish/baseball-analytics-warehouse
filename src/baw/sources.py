"""Clients for Baseball Savant and the MLB Stats API."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Mapping
from datetime import date
from itertools import batched
from typing import Any

import pyarrow.compute as pc
import requests
from pybaseball.datasources.statcast import get_statcast_data_from_csv
from tenacity import (
    RetryCallState,
    Retrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from baw.contracts import StatcastBatch, coerce_statcast

SAVANT_CSV_URL = "https://baseballsavant.mlb.com/statcast_search/csv"
SAVANT_ROW_LIMIT = 25_000
MLB_API_URL = "https://statsapi.mlb.com/api/v1"
MLB_SPORT_ID = 1

ATTEMPTS = 5
TIMEOUT_SECONDS = (10, 90)
IDS_PER_REQUEST = 100


class SourceError(RuntimeError):
    """Raised when a source does not return usable data."""


class TransientSourceError(SourceError):
    """Raised when asking again may succeed."""


class HttpClient:
    """Fetch a URL with a timeout, retrying failures that may clear up."""

    def __init__(
        self,
        get: Callable[..., requests.Response] = requests.get,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._get = get
        self._sleep = sleep

    def fetch[T](
        self, url: str, params: Mapping[str, Any], read: Callable[[requests.Response], T]
    ) -> T:
        """Return `read(response)`. `read` may raise TransientSourceError to ask again."""
        request = dict(params)

        def ask_for_a_fresh_copy(_: RetryCallState) -> None:
            # Savant caches its replies for up to an hour, including bad ones.
            request["_"] = time.time_ns()

        retrying = Retrying(
            retry=retry_if_exception_type(TransientSourceError),
            stop=stop_after_attempt(ATTEMPTS),
            wait=wait_exponential(multiplier=4, max=30),
            before_sleep=ask_for_a_fresh_copy,
            sleep=self._sleep,
            reraise=True,
        )
        result: T = retrying(self._fetch_once, url, request, read)
        return result

    def _fetch_once[T](
        self, url: str, params: Mapping[str, Any], read: Callable[[requests.Response], T]
    ) -> T:
        try:
            response = self._get(url, params=params, timeout=TIMEOUT_SECONDS)
        except requests.RequestException as error:
            # Covers refused and timed-out connections and downloads that were cut off.
            raise TransientSourceError(f"{url} did not answer: {error}") from error
        if response.status_code == 429 or response.status_code >= 500:
            raise TransientSourceError(f"{url} returned HTTP {response.status_code}")
        if not response.ok:
            raise SourceError(f"{url} returned HTTP {response.status_code}")
        return read(response)


class Savant:
    """Statcast pitches from Baseball Savant's CSV export."""

    def __init__(self, http: HttpClient) -> None:
        self._http = http

    def pitches(self, day: date, *, expect_pitches: bool) -> StatcastBatch:
        """Return every pitch on a date, for every game type.

        pybaseball's own query leaves out All-Star and exhibition games and never times out, so
        only its CSV parser is used here.
        """

        def read(response: requests.Response) -> StatcastBatch:
            text = response.content.decode("utf-8-sig")
            if not text.startswith(('"pitch_type"', "pitch_type")):
                raise TransientSourceError(f"Savant did not return pitch data for {day}")
            batch = coerce_statcast(get_statcast_data_from_csv(text))
            if expect_pitches and not batch.table.num_rows:
                raise TransientSourceError(f"Savant returned no pitches for {day}")
            if pc.any(pc.not_equal(batch.table.column("game_date"), day)).as_py():
                raise TransientSourceError(f"Savant returned pitches from another date for {day}")
            if batch.table.num_rows >= SAVANT_ROW_LIMIT:
                raise SourceError(f"Savant cut off its results for {day}")
            return batch

        params = {
            "all": "true",
            "type": "details",
            "player_type": "pitcher",
            "game_date_gt": day.isoformat(),
            "game_date_lt": day.isoformat(),
        }
        return self._http.fetch(SAVANT_CSV_URL, params, read)


class MlbStats:
    """Games, teams, players and venues from the MLB Stats API."""

    def __init__(self, http: HttpClient) -> None:
        self._http = http

    def schedule(self, start: date, end: date) -> list[dict[str, Any]]:
        params = {
            "sportId": MLB_SPORT_ID,
            "startDate": start.isoformat(),
            "endDate": end.isoformat(),
            "hydrate": "linescore",
        }
        days = self._get("schedule", params, "dates")
        return [game for day in days for game in day["games"]]

    def teams(self, season: int, team_ids: Iterable[int]) -> list[dict[str, Any]]:
        """Return teams as they were in a season.

        The season list holds only MLB clubs, so All-Star, national and college teams are looked
        up one at a time.
        """
        clubs = self._get("teams", {"sportId": MLB_SPORT_ID, "season": season}, "teams")
        teams = {club["id"]: club for club in clubs}
        wanted = sorted(set(team_ids))
        for team_id in wanted:
            if team_id not in teams:
                found = self._get(f"teams/{team_id}", {"season": season}, "teams")
                if not found:
                    raise SourceError(f"MLB has no team {team_id} in {season}")
                teams[team_id] = found[0]
        return [teams[team_id] for team_id in wanted]

    def people(self, player_ids: Iterable[int]) -> list[dict[str, Any]]:
        return self._by_id("people", "personIds", player_ids, {})

    def venues(self, venue_ids: Iterable[int]) -> list[dict[str, Any]]:
        return self._by_id(
            "venues", "venueIds", venue_ids, {"hydrate": "location,timezone,fieldInfo"}
        )

    def at_bats(self, game_pk: int) -> dict[int, bool]:
        """Say for each at-bat of a game whether Savant should list it.

        Savant leaves out an at-bat that ended before a pitch, for example because a runner was
        picked off for the third out. It does list the automatic balls of an intentional walk.
        """
        fields = "allPlays,about,atBatIndex,count,balls,strikes,playEvents,type"
        plays = self._get(f"game/{game_pk}/playByPlay", {"fields": fields}, "allPlays")
        try:
            return {
                play["about"]["atBatIndex"] + 1: not play["playEvents"]
                or play["count"]["balls"] + play["count"]["strikes"] > 0
                or any(event["type"] == "pitch" for event in play["playEvents"])
                for play in plays
            }
        except (KeyError, TypeError) as error:
            raise SourceError(f"MLB sent an unexpected play-by-play for game {game_pk}") from error

    def _by_id(
        self, path: str, parameter: str, ids: Iterable[int], params: Mapping[str, Any]
    ) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for batch in batched(sorted(set(ids)), IDS_PER_REQUEST):
            joined = ",".join(str(id_) for id_ in batch)
            records += self._get(path, {**params, parameter: joined}, path)
        return records

    def _get(self, path: str, params: Mapping[str, Any], key: str) -> list[dict[str, Any]]:
        def read(response: requests.Response) -> list[dict[str, Any]]:
            try:
                records: list[dict[str, Any]] = response.json()[key]
            except (requests.JSONDecodeError, KeyError, TypeError) as error:
                raise TransientSourceError(f"MLB returned no {key} for {path}") from error
            return records

        return self._http.fetch(f"{MLB_API_URL}/{path}", params, read)
