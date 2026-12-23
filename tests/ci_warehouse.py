"""Build the raw tables that dbt uses in CI, by running the real pipeline on made-up games.

    uv run python tests/ci_warehouse.py target/ci.duckdb

Each game is the Savant fixture with another date, type and pair of teams. Together they cover
every game type and the cases that are easy to get wrong.
"""

import sys
import tempfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent / "unit"))

import requests
from duckdb_warehouse import DuckDBWarehouse
from fakes import FakeWeb, complete_game_csv, game, response

from baw.service import Pipeline
from baw.sources import SAVANT_CSV_URL, MlbStats, Savant
from baw.store import LocalStore


@dataclass(frozen=True)
class FakeGame:
    game_pk: int
    day: str
    game_type: str
    away: int
    home: int
    pitches: dict[str, str] = field(default_factory=dict)
    resumed_on: str | None = None
    home_score: int = 1
    is_cancelled: bool = False

    def listings(self) -> list[dict[str, Any]]:
        first = game(
            self.game_pk, self.day, away=self.away, home=self.home, gameType=self.game_type
        )
        first["teams"]["home"]["score"] = self.home_score
        if self.is_cancelled:
            first["status"] = {"codedGameState": "C", "detailedState": "Cancelled"}
        if not self.resumed_on:
            return [first]
        return [first, first | {"gameDate": f"{self.resumed_on}T20:10:00Z"}]

    def csv(self) -> str:
        # The home team bats in every fake game, because the fixture is from a bottom half.
        final_score = {"post_home_score": str(self.home_score)}
        return complete_game_csv(
            self.game_pk, self.day, game_type=self.game_type, **final_score, **self.pitches
        )


GAMES = [
    # Suspended, and finished months later.
    FakeGame(632192, "2021-04-11", "R", away=121, home=146, resumed_on="2021-08-31"),
    # Savant calls Oakland ATH in every season. MLB calls it OAK until 2024.
    FakeGame(633001, "2021-06-15", "R", away=108, home=133, pitches={"home_team": "ATH"}),
    FakeGame(633002, "2021-07-13", "A", away=160, home=159),
    # Colombia and the Rockies share the abbreviation COL.
    FakeGame(831430, "2026-03-03", "E", away=134, home=792, pitches={"home_team": "COL"}),
    FakeGame(831431, "2026-03-04", "S", away=134, home=115, pitches={"home_team": "COL"}),
    # Two games on one date, one of them with a winner, and a game that was never played.
    FakeGame(823077, "2026-04-01", "R", away=147, home=146, home_score=2),
    FakeGame(823076, "2026-04-01", "R", away=134, home=119, is_cancelled=True),
    # The same batters play for St. Louis, and then for the Rockies.
    FakeGame(823078, "2026-04-01", "R", away=121, home=138),
    FakeGame(823079, "2026-04-02", "R", away=121, home=115, pitches={"home_team": "COL"}),
    FakeGame(840001, "2026-09-29", "F", away=121, home=138),
    FakeGame(840002, "2026-10-03", "D", away=121, home=138),
    FakeGame(840003, "2026-10-11", "L", away=121, home=138),
    FakeGame(840004, "2026-10-28", "W", away=147, home=119),
]

TEAMS = {
    108: ("Los Angeles Angels", "LAA", 1),
    115: ("Colorado Rockies", "COL", 1),
    119: ("Los Angeles Dodgers", "LAD", 1),
    121: ("New York Mets", "NYM", 1),
    133: ("Athletics", "ATH", 1),
    134: ("Pittsburgh Pirates", "PIT", 1),
    138: ("St. Louis Cardinals", "STL", 1),
    146: ("Miami Marlins", "MIA", 1),
    147: ("New York Yankees", "NYY", 1),
    159: ("American League All-Stars", "AL", 1),
    160: ("National League All-Stars", "NL", 1),
    792: ("Colombia", "COL", 51),
}


def team(team_id: int, season: int) -> dict[str, Any]:
    name, abbreviation, sport_id = TEAMS[team_id]
    if team_id == 133 and season < 2025:
        name, abbreviation = "Oakland Athletics", "OAK"
    return {
        "id": team_id,
        "season": season,
        "name": name,
        "abbreviation": abbreviation,
        "locationName": name.rsplit(" ", 1)[0],
        "sport": {"id": sport_id},
        "league": {"id": 103, "name": "Some League"},
        "division": {"id": 201, "name": "Some Division"} if sport_id == 1 else None,
    }


def person(player_id: int) -> dict[str, Any]:
    return {
        "id": player_id,
        "fullName": f"Player {player_id}",
        "primaryPosition": {"code": "6", "name": "Shortstop", "type": "Infielder"},
        "batSide": {"code": "S"},
        "pitchHand": {"code": "R"},
    }


VENUE = {
    "id": 14,
    "name": "Fixture Park",
    "location": {
        "city": "Toronto",
        "state": "Ontario",
        "country": "Canada",
        "defaultCoordinates": {"latitude": 43.6, "longitude": -79.4},
    },
    "timeZone": {"id": "America/Toronto"},
    "fieldInfo": {
        "turfType": "Artificial Turf",
        "roofType": "Retractable",
        "leftLine": 328,
        "leftCenter": 368,
        "center": 400,
        "rightCenter": 359,
        "rightLine": 327,
    },
}


def answer(url: str, params: dict[str, Any]) -> requests.Response:
    if url == SAVANT_CSV_URL:
        day = params["game_date_gt"]
        played = [item.csv() for item in GAMES if item.day == day and not item.is_cancelled]
        header = played[0].splitlines()[0]
        rows = [row for text in played for row in text.splitlines()[1:]]
        return response("\n".join([header, *rows]) + "\n")
    kind, _, id_ = url.rsplit("/v1/", 1)[1].partition("/")
    if kind == "schedule":
        first, last = params["startDate"], params["endDate"]
        found = [
            listing for item in GAMES if first <= item.day <= last for listing in item.listings()
        ]
        return response({"dates": [{"games": found}]})
    if kind == "teams":
        clubs = [key for key, (_, _, sport_id) in TEAMS.items() if sport_id == 1]
        wanted = [int(id_)] if id_ else clubs
        return response({"teams": [team(key, params["season"]) for key in wanted]})
    if kind == "people":
        ids = params["personIds"].split(",")
        return response({"people": [person(int(key)) for key in ids]})
    return response({"venues": [VENUE]})


def build(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    warehouse = DuckDBWarehouse(str(path))
    client = FakeWeb(answer).client()
    with tempfile.TemporaryDirectory() as folder:
        pipeline = Pipeline(LocalStore(Path(folder)), warehouse, Savant(client), MlbStats(client))
        for day in sorted({date.fromisoformat(item.day) for item in GAMES}):
            for outcome in pipeline.backfill(day, day):
                assert outcome.status == "published", outcome  # type: ignore[union-attr]
    warehouse.connection.close()


if __name__ == "__main__":
    build(Path(sys.argv[1]))
