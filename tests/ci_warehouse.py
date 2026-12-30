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
from fakes import FakeWeb, complete_game_csv, game, game_csv, response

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
    home_hits: int = 0
    plate_appearances: list[list[dict[str, str]]] = field(default_factory=list)
    is_cancelled: bool = False
    has_venue: bool = True

    def listings(self) -> list[dict[str, Any]]:
        first = game(
            self.game_pk, self.day, away=self.away, home=self.home, gameType=self.game_type
        )
        first["teams"]["home"]["score"] = self.home_score
        first["linescore"]["teams"]["home"]["hits"] = self.home_hits
        if self.is_cancelled:
            first["status"] = {"codedGameState": "C", "detailedState": "Cancelled"}
        if not self.has_venue:
            first["venue"] = {"link": "/api/v1/venues/null"}
        if not self.resumed_on:
            return [first]
        return [first, first | {"gameDate": f"{self.resumed_on}T20:10:00Z"}]

    def csv(self) -> str:
        # The home team bats in every fake game, because the fixture is from a bottom half.
        final_score = {"post_home_score": str(self.home_score)}
        columns = {"game_type": self.game_type, **final_score, **self.pitches}
        if self.plate_appearances:
            return game_csv(self.game_pk, self.day, self.plate_appearances, **columns)
        return complete_game_csv(self.game_pk, self.day, **columns)


def ends(
    event: str, *before: str, last: str = "hit_into_play", **values: str
) -> list[dict[str, str]]:
    """The pitches of a plate appearance: some descriptions, then one with the result."""
    final = {"description": last, "events": event, "des": f"Batter: {event}.", **values}
    return [*({"description": description} for description in before), final]


# Every event and every description once or more. 23 of the 25 are official plate appearances.
EVERY_PLAY = [
    ends("single", launch_speed="101.5", bb_type="line_drive"),
    # Unusual values, so a column that is published under the wrong name is noticed.
    ends(
        "double",
        "foul",
        batter="1001",
        pitcher="1002",
        fielder_2="1003",
        stand="L",
        p_throws="R",
        outs_when_up="2",
        balls="3",
        strikes="1",
        bat_score="4",
        fld_score="5",
        post_bat_score="7",
        launch_speed="95.0",
        launch_angle="21.0",
        launch_speed_angle="6",
        hit_location="8",
        if_fielding_alignment="Infield shade",
        of_fielding_alignment="Strategic",
        bb_type="line_drive",
        estimated_ba_using_speedangle="0.61",
        estimated_woba_using_speedangle="0.72",
        estimated_slg_using_speedangle="1.13",
        woba_value="1.25",
        woba_denom="1",
    ),
    # The only slider of its pitcher, and the only pitch at this count.
    ends(
        "triple",
        launch_speed="94.9",
        bb_type="fly_ball",
        pitch_type="SL",
        pitch_name="Slider",
        balls="2",
        strikes="0",
    ),
    ends("home_run", "ball", launch_speed="108.0", bb_type="fly_ball"),
    # A pitch whose type Savant does not know.
    ends("field_out", launch_speed="70.0", bb_type="popup", pitch_type="", pitch_name=""),
    ends("field_error", bb_type="ground_ball"),
    ends("force_out", bb_type="ground_ball"),
    ends("fielders_choice", bb_type="ground_ball"),
    ends("fielders_choice_out", bb_type="ground_ball"),
    ends("double_play", bb_type="line_drive"),
    ends("grounded_into_double_play", bb_type="ground_ball"),
    ends("triple_play", bb_type="line_drive"),
    ends("sac_fly", bb_type="fly_ball"),
    ends("sac_fly_double_play", bb_type="fly_ball"),
    ends("sac_bunt", bb_type="ground_ball"),
    ends("sac_bunt_double_play", bb_type="ground_ball"),
    ends("strikeout", "called_strike", "foul_tip", "swinging_pitchout", last="swinging_strike"),
    ends("strikeout", "missed_bunt", "bunt_foul_tip", "foul_pitchout", last="foul_bunt"),
    ends("strikeout_double_play", "automatic_strike", "foul", last="swinging_strike_blocked"),
    ends("walk", "ball", "blocked_ball", "pitchout", last="intent_ball"),
    ends("intent_walk", *["automatic_ball"] * 3, last="automatic_ball"),
    ends("hit_by_pitch", last="hit_by_pitch"),
    ends("catcher_interf", last="foul"),
    ends("truncated_pa", last="ball"),
    [{"description": "ball"}],
]

# In this order:
# 1. A pinch hitter strikes out after the first batter left with two strikes.
# 2. A hit batter whose result Savant left empty.
# 3. An illegal shift.
# 4. A batter who is out for getting in the catcher's way. Savant marks the pitch as in play.
# 5. A catcher who gets in the batter's way.
# 6. A fielder who gets in a runner's way, after an ordinary error.
SCORING_RULES = [
    [
        {"description": "called_strike", "strikes": "0", "batter": "1004"},
        {"description": "foul", "strikes": "1", "batter": "1004"},
        {
            "description": "swinging_strike",
            "strikes": "2",
            "batter": "1005",
            "events": "strikeout",
            "des": "Player 1005 strikes out swinging.",
        },
    ],
    [{"description": "hit_by_pitch", "batter": "1007"}],
    [
        {
            "description": "hit_into_play",
            "batter": "1006",
            "events": "field_error",
            "des": "Player 1006 reaches on a defensive shift violation error by the shortstop.",
        }
    ],
    [
        {
            "description": "blocked_ball",
            "type": "X",
            "batter": "1008",
            "events": "field_out",
            "des": "Player 1008 out on batter interference.",
        }
    ],
    [
        {
            "description": "hit_into_play",
            "batter": "1009",
            "events": "field_error",
            "des": "Player 1009 reaches on an interference error by the catcher.",
        }
    ],
    [
        {
            "description": "hit_into_play",
            "batter": "1010",
            "events": "field_error",
            "des": "Player 1010 reaches on a fielding error by the shortstop. "
            "Player 1009 advances to 3rd, on an interference error by the third baseman.",
        }
    ],
]

GAMES = [
    # Suspended, and finished months later.
    FakeGame(632192, "2021-04-11", "R", away=121, home=146, resumed_on="2021-08-31"),
    # Savant calls Oakland ATH in every season. MLB calls it OAK until 2024.
    FakeGame(633001, "2021-06-15", "R", away=108, home=133, pitches={"home_team": "ATH"}),
    FakeGame(633002, "2021-07-13", "A", away=160, home=159),
    # Colombia and the Rockies share the abbreviation COL.
    FakeGame(831430, "2026-03-03", "E", away=134, home=792, pitches={"home_team": "COL"}),
    FakeGame(831431, "2026-03-04", "S", away=134, home=115, pitches={"home_team": "COL"}),
    # MLB gives no venue for some exhibition games abroad.
    FakeGame(794238, "2025-03-24", "E", away=121, home=146, has_venue=False),
    # Two games on one date, one of them with a winner, and a game that was never played.
    FakeGame(823077, "2026-04-01", "R", away=147, home=146, home_score=2),
    FakeGame(823076, "2026-04-01", "R", away=134, home=119, is_cancelled=True),
    # The same batters play for St. Louis, and then for the Rockies.
    FakeGame(823078, "2026-04-01", "R", away=121, home=138),
    FakeGame(823079, "2026-04-02", "R", away=121, home=115, pitches={"home_team": "COL"}),
    FakeGame(823500, "2026-06-01", "R", 121, 138, home_hits=4, plate_appearances=EVERY_PLAY),
    FakeGame(823501, "2026-06-02", "R", 121, 138, plate_appearances=SCORING_RULES),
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
