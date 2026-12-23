"""Schemas for MLB reference data and the rules for reading API records into them."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime
from typing import Any

import pyarrow as pa

Record = Mapping[str, Any]

COMPLETED = "F"
"""The status code of a finished game. Postponed and cancelled games also count as "Final"."""

HALVES = {True: "Top", False: "Bot"}
"""Half-innings by the API's `isTopInning`, named as Statcast names them."""

GAME_SCHEMA = pa.schema(
    [
        pa.field("game_pk", pa.int64(), nullable=False),
        pa.field("official_date", pa.date32(), nullable=False),
        pa.field("start_time", pa.timestamp("us", tz="UTC"), nullable=False),
        pa.field("season", pa.int64(), nullable=False),
        pa.field("game_type", pa.string(), nullable=False),
        pa.field("status_code", pa.string(), nullable=False),
        pa.field("status", pa.string(), nullable=False),
        pa.field("away_team_id", pa.int64(), nullable=False),
        pa.field("home_team_id", pa.int64(), nullable=False),
        pa.field("away_score", pa.int64()),
        pa.field("home_score", pa.int64()),
        pa.field("away_hits", pa.int64()),
        pa.field("home_hits", pa.int64()),
        pa.field("last_inning", pa.int64()),
        pa.field("last_half", pa.string()),
        pa.field("venue_id", pa.int64(), nullable=False),
    ]
)

TEAM_SCHEMA = pa.schema(
    [
        pa.field("team_id", pa.int64(), nullable=False),
        pa.field("season", pa.int64(), nullable=False),
        pa.field("name", pa.string(), nullable=False),
        pa.field("team_name", pa.string()),
        pa.field("abbreviation", pa.string()),
        pa.field("location_name", pa.string()),
        pa.field("sport_id", pa.int64()),
        pa.field("league_id", pa.int64()),
        pa.field("league_name", pa.string()),
        pa.field("division_id", pa.int64()),
        pa.field("division_name", pa.string()),
    ]
)

PLAYER_SCHEMA = pa.schema(
    [
        pa.field("player_id", pa.int64(), nullable=False),
        pa.field("full_name", pa.string(), nullable=False),
        pa.field("primary_position_code", pa.string()),
        pa.field("primary_position_name", pa.string()),
        pa.field("primary_position_type", pa.string()),
        pa.field("bat_side_code", pa.string()),
        pa.field("pitch_hand_code", pa.string()),
    ]
)

VENUE_SCHEMA = pa.schema(
    [
        pa.field("venue_id", pa.int64(), nullable=False),
        pa.field("name", pa.string(), nullable=False),
        pa.field("city", pa.string()),
        pa.field("state", pa.string()),
        pa.field("country", pa.string()),
        pa.field("latitude", pa.float64()),
        pa.field("longitude", pa.float64()),
        pa.field("time_zone_id", pa.string()),
        pa.field("turf_type", pa.string()),
        pa.field("roof_type", pa.string()),
        pa.field("left_line", pa.int64()),
        pa.field("left_center", pa.int64()),
        pa.field("center", pa.int64()),
        pa.field("right_center", pa.int64()),
        pa.field("right_line", pa.int64()),
    ]
)


def games_table(listings: Iterable[Record], start: date, end: date) -> pa.Table:
    """Read schedule listings into one row per game officially dated within the range.

    A postponed or suspended game is listed on more than one date.
    """
    listings_by_game: dict[int, list[Record]] = {}
    for listing in listings:
        if start <= date.fromisoformat(listing["officialDate"]) <= end:
            listings_by_game.setdefault(listing["gamePk"], []).append(listing)
    games = [_choose_listing(listings_by_game[game_pk]) for game_pk in sorted(listings_by_game)]
    rows = [
        {
            "game_pk": game["gamePk"],
            "official_date": date.fromisoformat(game["officialDate"]),
            "start_time": datetime.fromisoformat(game["gameDate"]),
            "season": int(game["season"]),
            "game_type": game["gameType"],
            "status_code": game["status"]["codedGameState"],
            "status": game["status"]["detailedState"],
            "away_team_id": game["teams"]["away"]["team"]["id"],
            "home_team_id": game["teams"]["home"]["team"]["id"],
            "away_score": game["teams"]["away"].get("score"),
            "home_score": game["teams"]["home"].get("score"),
            "away_hits": _nested(game, "linescore", "teams", "away", "hits"),
            "home_hits": _nested(game, "linescore", "teams", "home", "hits"),
            "last_inning": _nested(game, "linescore", "currentInning"),
            "last_half": HALVES.get(_nested(game, "linescore", "isTopInning")),
            "venue_id": game["venue"]["id"],
        }
        for game in games
    ]
    return pa.Table.from_pylist(rows, schema=GAME_SCHEMA)


def teams_table(teams: Iterable[Record]) -> pa.Table:
    rows = [
        {
            "team_id": team["id"],
            "season": team["season"],
            "name": team["name"],
            "team_name": team.get("teamName"),
            "abbreviation": team.get("abbreviation"),
            "location_name": team.get("locationName"),
            "sport_id": _nested(team, "sport", "id"),
            "league_id": _nested(team, "league", "id"),
            "league_name": _nested(team, "league", "name"),
            "division_id": _nested(team, "division", "id"),
            "division_name": _nested(team, "division", "name"),
        }
        for team in sorted(teams, key=lambda team: (team["id"], team["season"]))
    ]
    return pa.Table.from_pylist(rows, schema=TEAM_SCHEMA)


def players_table(people: Iterable[Record]) -> pa.Table:
    rows = [
        {
            "player_id": person["id"],
            "full_name": person["fullName"],
            "primary_position_code": _nested(person, "primaryPosition", "code"),
            "primary_position_name": _nested(person, "primaryPosition", "name"),
            "primary_position_type": _nested(person, "primaryPosition", "type"),
            "bat_side_code": _nested(person, "batSide", "code"),
            "pitch_hand_code": _nested(person, "pitchHand", "code"),
        }
        for person in sorted(people, key=lambda person: person["id"])
    ]
    return pa.Table.from_pylist(rows, schema=PLAYER_SCHEMA)


def venues_table(venues: Iterable[Record]) -> pa.Table:
    rows = [
        {
            "venue_id": venue["id"],
            "name": venue["name"],
            "city": _nested(venue, "location", "city"),
            "state": _nested(venue, "location", "state"),
            "country": _nested(venue, "location", "country"),
            "latitude": _nested(venue, "location", "defaultCoordinates", "latitude"),
            "longitude": _nested(venue, "location", "defaultCoordinates", "longitude"),
            "time_zone_id": _nested(venue, "timeZone", "id"),
            "turf_type": _nested(venue, "fieldInfo", "turfType"),
            "roof_type": _nested(venue, "fieldInfo", "roofType"),
            "left_line": _nested(venue, "fieldInfo", "leftLine"),
            "left_center": _nested(venue, "fieldInfo", "leftCenter"),
            "center": _nested(venue, "fieldInfo", "center"),
            "right_center": _nested(venue, "fieldInfo", "rightCenter"),
            "right_line": _nested(venue, "fieldInfo", "rightLine"),
        }
        for venue in sorted(venues, key=lambda venue: venue["id"])
    ]
    return pa.Table.from_pylist(rows, schema=VENUE_SCHEMA)


def _choose_listing(listings: list[Record]) -> Record:
    """Keep the earliest finished listing, or the latest one if the game was never finished.

    A suspended game is finished on both dates and belongs to its original start.
    """
    in_order = sorted(listings, key=lambda listing: listing["gameDate"])
    finished = [game for game in in_order if game["status"]["codedGameState"] == COMPLETED]
    return finished[0] if finished else in_order[-1]


def _nested(record: Record, *path: str) -> Any:
    value: Any = record
    for key in path:
        value = (value or {}).get(key)
    return value
