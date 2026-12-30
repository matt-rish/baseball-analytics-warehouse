"""Compiles the example analyses, and runs them on made-up rows in the marts of the CI warehouse."""

import json
import re
import shutil
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import duckdb
import pytest

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "tests"))

from ci_warehouse import build  # noqa: E402
from test_dbt_project import run_dbt  # noqa: E402

from baw.metrics import load_catalog  # noqa: E402

FOLDER = ROOT / "analyses"
NAMES = [
    "batting_season_line",
    "pitch_usage",
    "release_velocity",
    "whiff_rate",
    "year_over_year_ops",
]
Row = Mapping[str, Any]
Run = Callable[[str, str, Sequence[Row]], list[tuple[Any, ...]]]

PITCHES = "tbl_pitch_type_count"
FASTBALL = {"pitcher_id": 1002, "season": 2026, "game_type": "R", "pitch_type": "FF"}
SEASON = {"batter_id": 1001, "season": 2026, "game_type": "R", "plate_appearances": 600}
CHANGE = SEASON | {"previous_plate_appearances": 600, "on_base_plus_slugging_change": 0.1}


@pytest.fixture(scope="module")
def compiled(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("analyses")
    build(folder / "ci.duckdb")
    assert run_dbt(folder, "build", "--target", "ci").returncode == 0
    result = run_dbt(folder, "compile", "--target", "ci", "--select", "resource_type:analysis")
    assert result.returncode == 0, result.stdout[-3000:]
    return folder


@pytest.fixture
def run(compiled: Path, tmp_path: Path) -> Run:
    """Run an analysis on a mart that holds only the given rows."""

    def run(name: str, mart: str, rows: Sequence[Row]) -> list[tuple[Any, ...]]:
        # The compiled SQL calls the database by the name of its file.
        path = Path(shutil.copy(compiled / "ci.duckdb", tmp_path / "ci.duckdb"))
        with duckdb.connect(str(path)) as connection:
            connection.execute(
                f"create temp table template as select * from baw_analytics.{mart} limit 1"
            )
            connection.execute(f"delete from baw_analytics.{mart}")
            for row in rows:
                values = ", ".join(f"? as {column}" for column in row)
                connection.execute(
                    f"insert into baw_analytics.{mart} select * replace ({values}) from template",
                    list(row.values()),
                )
            sql = (compiled / f"target/compiled/baw/analyses/{name}.sql").read_text()
            return connection.execute(sql).fetchall()

    return run


@pytest.fixture(scope="module")
def players(compiled: Path) -> list[tuple[int, str]]:
    """Thirteen players that the joins can find."""
    with duckdb.connect(str(compiled / "ci.duckdb"), read_only=True) as connection:
        return connection.execute(
            "select player_id, player_name from baw_analytics.dim_player order by 1 limit 13"
        ).fetchall()


@pytest.fixture(scope="module")
def nodes(compiled: Path) -> dict[str, dict[str, Any]]:
    manifest: dict[str, dict[str, Any]] = json.loads(
        (compiled / "target/manifest.json").read_text()
    )["nodes"]
    return manifest


def test_every_analysis_is_described_and_has_a_finding(nodes: dict[str, dict[str, Any]]) -> None:
    described = {
        node["name"]: node["description"]
        for node in nodes.values()
        if node["resource_type"] == "analysis"
    }
    findings = (FOLDER / "README.md").read_text()

    assert sorted(path.stem for path in FOLDER.glob("*.sql")) == NAMES
    assert sorted(described) == NAMES
    assert all(described.values())
    assert sorted(re.findall(r"\]\((\w+)\.sql\)", findings)) == NAMES


@pytest.mark.parametrize("name", NAMES)
def test_analyses_read_only_the_published_tables(
    nodes: dict[str, dict[str, Any]], name: str
) -> None:
    node = nodes[f"analysis.baw.{name}"]
    datasets = {nodes[parent]["schema"] for parent in node["depends_on"]["nodes"]}

    assert datasets == {"baw_analytics"}
    assert set(re.findall(r"\bbaw_\w+", node["compiled_code"])) == {"baw_analytics"}


@pytest.mark.parametrize(
    ("name", "metric", "mart", "row", "column", "limit"),
    [
        ("pitch_usage", "pitch_usage_rate", PITCHES, FASTBALL, "pitches", 100),
        ("release_velocity", "average_release_velocity", PITCHES, FASTBALL, "tracked_pitches", 50),
        ("whiff_rate", "whiff_rate", PITCHES, FASTBALL, "swings", 200),
        ("batting_season_line", "ops", "tbl_player_season", SEASON, "plate_appearances", 502),
        ("year_over_year_ops", "ops", "tbl_year_over_year", CHANGE, "plate_appearances", 300),
        (
            "year_over_year_ops",
            "ops",
            "tbl_year_over_year",
            CHANGE,
            "previous_plate_appearances",
            300,
        ),
    ],
)
def test_small_samples_and_other_games_are_left_out(
    run: Run, name: str, metric: str, mart: str, row: Row, column: str, limit: int
) -> None:
    [minimum] = [item.minimum_sample for item in load_catalog().metrics if item.name == metric]
    enough = {**row, column: limit}

    assert limit >= minimum
    assert len(run(name, mart, [enough])) == 1
    assert run(name, mart, [{**row, column: limit - 1}]) == []
    assert run(name, mart, [enough | {"game_type": "S"}]) == []


def test_pitch_usage_is_a_share_of_every_known_pitch(run: Run) -> None:
    """A type is listed from 1%. The slurve is below that, but it is one of the 1,000 pitches."""
    rows = [
        FASTBALL | {"strikes": 0, "pitch_name": "4-Seam Fastball", "pitches": 400},
        FASTBALL | {"strikes": 1, "pitch_name": "4-Seam Fastball", "pitches": 200},
        FASTBALL | {"pitch_type": "ST", "pitch_name": "Sweeper", "pitches": 381},
        FASTBALL | {"pitch_type": "FS", "pitch_name": "Split-Finger", "pitches": 10},
        FASTBALL | {"pitch_type": "SV", "pitch_name": "Slurve", "pitches": 9},
        FASTBALL | {"pitch_type": "UN", "pitch_name": "Unknown", "pitches": 500},
        FASTBALL | {"season": 2025, "pitch_name": "4-Seam Fastball", "pitches": 100},
    ]

    assert run("pitch_usage", PITCHES, rows) == [
        (2025, "FF", "4-Seam Fastball", 100, 100.0),
        (2026, "FF", "4-Seam Fastball", 600, 60.0),
        (2026, "ST", "Sweeper", 381, 38.1),
        (2026, "FS", "Split-Finger", 10, 1.0),
    ]


def test_release_velocity_weighs_every_pitch_the_same(run: Run) -> None:
    """The second pitcher has enough pitches only when both teams are added up.

    The third averages exactly 97 mph, and the fourth just less.
    """
    rows = [
        FASTBALL | {"tracked_pitches": 60, "release_speed_total": 60 * 98.0},
        FASTBALL
        | {"pitcher_id": 1003, "team_id": 121, "tracked_pitches": 40}
        | {"release_speed_total": 40 * 92.0},
        FASTBALL
        | {"pitcher_id": 1003, "team_id": 138, "tracked_pitches": 60}
        | {"release_speed_total": 60 * 92.0},
        FASTBALL | {"pitcher_id": 1004, "tracked_pitches": 50, "release_speed_total": 50 * 97.0},
        FASTBALL | {"pitcher_id": 1005, "tracked_pitches": 50, "release_speed_total": 50 * 96.9},
        FASTBALL | {"pitch_type": "SL", "tracked_pitches": 90, "release_speed_total": 90 * 85.0},
    ]

    # (60 * 98 + 100 * 92 + 50 * 97 + 50 * 96.9) / 260
    assert run("release_velocity", PITCHES, rows) == [(2026, 4, 260, 95.29, 2, 98.0)]


def test_whiff_rate_ranks_the_pitches_of_each_pitcher(run: Run) -> None:
    """The first slider has enough swings only when both teams and both counts are added up."""
    slider = FASTBALL | {"pitch_type": "SL", "pitch_name": "Slider"}
    rows = [
        slider | {"team_id": 121, "strikes": 0, "swings": 120, "whiffs": 60},
        slider | {"team_id": 138, "strikes": 2, "swings": 80, "whiffs": 20},
        slider | {"pitch_type": "UN", "pitch_name": "Unknown", "swings": 300, "whiffs": 300},
        FASTBALL | {"pitch_name": "4-Seam Fastball", "swings": 300, "whiffs": 60},
        slider | {"pitcher_id": 1003, "swings": 200, "whiffs": 100},
        slider | {"pitcher_id": 1003, "season": 2025, "swings": 400, "whiffs": 400},
    ]

    assert run("whiff_rate", PITCHES, rows) == [
        ("Player 1003", "SL", "Slider", 200, 100, 50.0),
        ("Player 1002", "SL", "Slider", 200, 80, 40.0),
        ("Player 1002", "FF", "4-Seam Fastball", 300, 60, 20.0),
    ]


def test_batting_season_line_ranks_by_ops(run: Run) -> None:
    line = SEASON | {
        "team_count": 2,
        "home_runs": 30,
        "batting_average": 0.3,
        "on_base_percentage": 0.4,
        "slugging_percentage": 0.5,
        "on_base_plus_slugging": 0.9,
        "hard_hit_rate": 0.4567,
    }
    rows = [
        line,
        line | {"batter_id": 1003, "slugging_percentage": 0.6, "on_base_plus_slugging": 1.0},
        line | {"batter_id": 1003, "season": 2025, "on_base_plus_slugging": 1.2},
    ]

    assert run("batting_season_line", "tbl_player_season", rows) == [
        ("Player 1003", 2, 600, 30, 0.3, 0.4, 0.6, 1.0, 45.7),
        ("Player 1001", 2, 600, 30, 0.3, 0.4, 0.5, 0.9, 45.7),
    ]


@pytest.mark.parametrize(
    ("name", "mart", "row", "player", "column", "position"),
    [
        ("whiff_rate", PITCHES, FASTBALL | {"swings": 200}, "pitcher_id", "whiffs", 4),
        (
            "batting_season_line",
            "tbl_player_season",
            SEASON,
            "batter_id",
            "on_base_plus_slugging",
            7,
        ),
    ],
)
def test_rankings_show_the_ten_best(
    run: Run,
    players: list[tuple[int, str]],
    name: str,
    mart: str,
    row: Row,
    player: str,
    column: str,
    position: int,
) -> None:
    rows = [{**row, player: key, column: rank} for rank, (key, _) in enumerate(players[:11], 1)]

    found = run(name, mart, rows)

    assert [line[0] for line in found] == [name for _, name in players[10:0:-1]]
    assert [line[position] for line in found] == list(range(11, 1, -1))


def test_year_over_year_shows_the_largest_changes_both_ways(
    run: Run, players: list[tuple[int, str]]
) -> None:
    """Twelve batters with changes from -6 to +5 points. Those with the best OPS lost the most.

    A thirteenth missed the season before, and one of the twelve gained the most in that season.
    """
    rows = [
        CHANGE
        | {"batter_id": batter, "previous_on_base_plus_slugging": 0.8 - change / 50}
        | {
            "on_base_plus_slugging": 0.8 - change / 100,
            "on_base_plus_slugging_change": change / 100,
        }
        for change, (batter, _) in enumerate(players[:12], start=-6)
    ]
    rows.append(
        CHANGE
        | {"batter_id": players[12][0], "previous_plate_appearances": None}
        | {"previous_on_base_plus_slugging": None, "on_base_plus_slugging_change": None}
    )
    rows.append(rows[0] | {"season": 2025, "on_base_plus_slugging_change": 0.5})

    found = run("year_over_year_ops", "tbl_year_over_year", rows)

    names = [name for _, name in players]
    assert [(row[0], row[5]) for row in found] == [
        *((names[change + 6], change / 100) for change in (5, 4, 3, 2, 1)),
        *((names[change + 6], change / 100) for change in (-2, -3, -4, -5, -6)),
    ]
    assert found[0][1:5] == (600, 600, 0.7, 0.75)
    assert {row[6] for row in found} == {12}
