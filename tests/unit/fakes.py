"""Stand-ins for the source websites, used at the HTTP boundary."""

import csv
import io
import json
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import requests

from baw.sources import SAVANT_CSV_URL, HttpClient

SAVANT_CSV = (Path(__file__).parents[1] / "fixtures/savant/2026-04-01.csv").read_text()
SAVANT_HEADER = SAVANT_CSV.splitlines()[0] + "\n"
GAME_PK = 823078
"""The game in the Savant fixture."""


def complete_game_csv(game_pk: int = GAME_PK, day: str = "2026-04-01", **columns: str) -> str:
    """The Savant fixture, renumbered as a whole game with two batters and a 1-1 score.

    `columns` replaces values in every row.
    """
    rows = list(csv.DictReader(io.StringIO(SAVANT_CSV)))
    for row in rows:
        row["at_bat_number"] = str(int(row["at_bat_number"]) - 80)
        row["game_pk"] = str(game_pk)
        row["game_date"] = day
        row["game_year"] = day[:4]
        row |= columns
    file = io.StringIO()
    writer = csv.DictWriter(file, rows[0], quoting=csv.QUOTE_ALL, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return file.getvalue()


def add_column(text: str) -> str:
    header, *rows = text.splitlines()
    return "\n".join([f'{header},"new_metric"', *(f'{row},"1"' for row in rows)]) + "\n"


def response(body: str | dict[str, Any], status: int = 200) -> requests.Response:
    reply = requests.Response()
    reply.status_code = status
    reply._content = (body if isinstance(body, str) else json.dumps(body)).encode()
    return reply


class FakeWeb:
    """Answers requests from a function or a fixed sequence, and records what was asked."""

    def __init__(
        self,
        answers: Callable[[str, dict[str, Any]], requests.Response]
        | Iterable[requests.Response | Exception],
    ) -> None:
        self._answer = answers if callable(answers) else None
        self._sequence = None if callable(answers) else iter(answers)
        self.requests: list[tuple[str, dict[str, Any]]] = []
        self.waits: list[float] = []

    def get(self, url: str, params: dict[str, Any], timeout: object) -> requests.Response:
        assert timeout, "every request needs a timeout"
        self.requests.append((url, dict(params)))
        if self._answer:
            return self._answer(url, params)
        assert self._sequence is not None
        answer = next(self._sequence)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def client(self) -> HttpClient:
        return HttpClient(get=self.get, sleep=self.waits.append)


def game(
    game_pk: int = 1,
    official_date: str = "2026-04-01",
    code: str = "F",
    status: str = "Final",
    away: int = 115,
    home: int = 141,
    **overrides: Any,
) -> dict[str, Any]:
    return {
        "gamePk": game_pk,
        "gameDate": f"{official_date}T17:07:00Z",
        "officialDate": official_date,
        "season": official_date[:4],
        "gameType": "R",
        "status": {"codedGameState": code, "detailedState": status},
        "teams": {
            "away": {"team": {"id": away}, "score": 1},
            "home": {"team": {"id": home}, "score": 1},
        },
        "linescore": {
            "currentInning": 11,
            "isTopInning": False,
            "teams": {"away": {"hits": 0}, "home": {"hits": 0}},
        },
        "venue": {"id": 14},
    } | overrides


def one_game(url: str, params: dict[str, Any]) -> requests.Response:
    """Answer with the game in the Savant fixture and complete reference data."""
    if url == SAVANT_CSV_URL:
        return response(complete_game_csv())
    if url.endswith("/schedule"):
        return response({"dates": [{"games": [game(GAME_PK)]}]})
    if url.endswith("/teams"):
        clubs = [{"id": id_, "season": 2026, "name": str(id_)} for id_ in (115, 141)]
        return response({"teams": clubs})
    if url.endswith("/people"):
        ids = params["personIds"].split(",")
        return response({"people": [{"id": int(id_), "fullName": id_} for id_ in ids]})
    return response({"venues": [{"id": 14, "name": "Rogers Centre"}]})
