"""Builds the whole dbt project on the CI warehouse, and checks what it publishes."""

import json
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import pytest
import yaml

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "tests"))

from ci_warehouse import GAMES, build  # noqa: E402
from test_dbt_project import run_dbt  # noqa: E402

from baw.config import SNAPSHOT_THROUGH_DATE  # noqa: E402

Query = Callable[[str], list[tuple[Any, ...]]]
Built = tuple[Path, subprocess.CompletedProcess[str]]


@pytest.fixture(scope="module")
def raw_tables(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("raw") / "ci.duckdb"
    build(path)
    return path


@pytest.fixture(scope="module")
def built(raw_tables: Path, tmp_path_factory: pytest.TempPathFactory) -> Built:
    folder = tmp_path_factory.mktemp("dbt")
    shutil.copy(raw_tables, folder / "ci.duckdb")
    return folder, run_dbt(folder, "build", "--target", "ci")


@pytest.fixture(scope="module")
def query(built: Built) -> Query:
    connection = duckdb.connect(str(built[0] / "ci.duckdb"), read_only=True)
    return lambda sql: connection.execute(sql).fetchall()


def test_project_builds_and_every_data_test_passes(
    built: Built,
) -> None:
    result = built[1]

    assert result.returncode == 0, result.stdout[-3000:]
    assert "WARN=0 ERROR=0 SKIP=0" in result.stdout


def test_every_game_type_reaches_the_fact(query: Query) -> None:
    rows = query(
        "select game_type, count(*) from baw_analytics.fct_pitches "
        "where game_pk != 823500 group by 1"
    )

    assert dict(rows) == {"E": 16, "S": 8, "R": 48, "A": 8, "F": 8, "D": 8, "L": 8, "W": 8}
    assert query("select max(game_date)::varchar from baw_analytics.fct_pitches") == [
        ("2026-10-28",)
    ]


def test_home_team_bats_in_the_bottom_half(query: Query) -> None:
    rows = query(
        "select distinct game_pk, batting_team_id, fielding_team_id, inning_half "
        "from baw_analytics.fct_pitches order by 1"
    )

    played = [item for item in GAMES if not item.is_cancelled]
    assert rows == sorted((item.game_pk, item.home, item.away, "Bot") for item in played)


def test_traded_player_keeps_the_team_of_each_game(query: Query) -> None:
    rows = query(
        "select p.game_date::varchar, t.team_name from baw_analytics.fct_pitches as p "
        "join baw_analytics.dim_team as t on t.team_id = p.batting_team_id and t.season = p.season "
        "where p.batter_id = 671056 and p.game_pk in (823078, 823079) group by all order by 1"
    )

    assert rows == [("2026-04-01", "St. Louis Cardinals"), ("2026-04-02", "Colorado Rockies")]


def test_colombia_is_not_the_rockies(query: Query) -> None:
    rows = query(
        "select g.game_type, t.team_name, t.is_mlb_club from baw_analytics.dim_game as g "
        "join baw_analytics.dim_team as t on t.team_id = g.home_team_id and t.season = g.season "
        "where t.abbreviation = 'COL' and g.game_type in ('E', 'S') order by 1"
    )

    assert rows == [("E", "Colombia", False), ("S", "Colorado Rockies", True)]


def test_oakland_has_its_name_of_that_season(query: Query) -> None:
    assert query(
        "select team_name, abbreviation from baw_analytics.dim_team "
        "where team_id = 133 and season = 2021"
    ) == [("Oakland Athletics", "OAK")]


def test_all_star_teams_are_not_clubs(query: Query) -> None:
    assert query(
        "select distinct is_mlb_club from baw_analytics.dim_team where team_id in (159, 160)"
    ) == [(False,)]


def test_suspended_game_keeps_its_original_date(query: Query) -> None:
    assert query(
        "select game_date::varchar, count(*) over () from baw_analytics.dim_game "
        "where game_pk = 632192"
    ) == [("2021-04-11", 1)]


def count(condition: str) -> str:
    return f"count(case when {condition} then 1 end)"


def test_every_play_adds_up_to_the_official_statistics(query: Query) -> None:
    """The totals of EVERY_PLAY, worked out by hand from the rules of scoring."""
    names = (
        "is_at_bat",
        "is_hit",
        "is_walk",
        "is_strikeout",
        "is_hit_by_pitch",
        "is_sacrifice_fly",
        "is_batted_ball",
        "is_hard_hit",
    )
    [row] = query(
        f"select count(*), {', '.join(count(name) for name in names)}, sum(total_bases)::int "
        "from baw_analytics.fct_plate_appearances where game_pk = 823500"
    )

    assert row == (23, 15, 4, 2, 3, 1, 2, 16, 3, 10)


def test_every_pitch_counts_as_it_should(query: Query) -> None:
    """The totals of EVERY_PLAY, worked out by hand.

    Swings: 16 in play, 5 fouls (one on a bunt, one on a pitchout, one interfered with),
    2 foul tips and 4 misses.
    Whiffs: the misses and the foul tips, as Savant counts them.
    Strikes: the 27 swings and 1 called strike. The automatic strike was never thrown.
    """
    names = ("is_automatic", "is_swing", "is_whiff", "is_strike", "is_batted_ball", "is_hard_hit")
    [row] = query(
        f"select count(*), {', '.join(count(name) for name in names)} "
        "from baw_analytics.fct_pitches where game_pk = 823500"
    )

    assert row == (41, 5, 27, 6, 28, 16, 3)


def test_every_plate_appearance_column_holds_what_it_says(query: Query, built: Built) -> None:
    [columns] = [
        list(node["columns"])
        for node in json.loads((built[0] / "target/manifest.json").read_text())["nodes"].values()
        if node["name"] == "fct_plate_appearances"
    ]
    [row] = query(
        f"select {', '.join(columns)} from baw_analytics.fct_plate_appearances "
        "where plate_appearance_key = '823500-2'"
    )

    assert dict(zip(columns, row, strict=True)) == {
        "plate_appearance_key": "823500-2",
        "game_pk": 823500,
        "at_bat_number": 2,
        "game_date": date(2026, 6, 1),
        "season": 2026,
        "game_type": "R",
        "batter_id": 1001,
        "pitcher_id": 1002,
        "catcher_id": 1003,
        "batting_team_id": 138,
        "fielding_team_id": 121,
        "batting_team_season_key": "138-2026",
        "fielding_team_season_key": "121-2026",
        "batter_side": "L",
        "pitcher_hand": "R",
        "inning": 11,
        "inning_half": "Bot",
        "outs": 2,
        "batting_score": 1,
        "fielding_score": 5,
        "runs_scored": 6,
        "pitches_thrown": 2,
        "event": "double",
        "play_description": "Batter: double.",
        "is_at_bat": True,
        "is_hit": True,
        "is_walk": False,
        "is_strikeout": False,
        "is_hit_by_pitch": False,
        "is_sacrifice_fly": False,
        "total_bases": 2,
        "is_batted_ball": True,
        "is_hard_hit": True,
        "batted_ball_type": "line_drive",
        "launch_speed": 95.0,
        "launch_angle": 21.0,
        "expected_batting_average": 0.61,
        "expected_woba": 0.72,
        "expected_slugging": 1.13,
        "woba_value": 1.25,
        "woba_denominator": 1.0,
    }


@pytest.mark.parametrize(
    ("fact", "source"),
    [("fct_pitches", "int_pitch_flags"), ("fct_plate_appearances", "int_plate_appearances")],
)
def test_facts_publish_each_column_under_its_own_name(query: Query, fact: str, source: str) -> None:
    names = query(f"select column_name from (describe baw_analytics.{fact}) order by 1")
    columns = ", ".join(name for (name,) in names)

    assert query(
        f"select count(*) from (select {columns} from baw_analytics.{fact} "
        f"except select {columns} from baw_intermediate.{source})"
    ) == [(0,)]


@pytest.mark.parametrize("fact", ["fct_pitches", "fct_plate_appearances"])
def test_no_two_columns_look_the_same_in_the_test_data(query: Query, fact: str) -> None:
    """Otherwise the tests could not notice that two columns were swapped."""
    names = [name for (name,) in query(f"select column_name from (describe baw_analytics.{fact})")]
    rows = query(f"select * from baw_analytics.{fact}")
    columns: dict[tuple[Any, ...], list[str]] = {}
    for name, values in zip(names, zip(*rows, strict=True), strict=True):
        columns.setdefault(values, []).append(name)

    assert [same for same in columns.values() if len(same) > 1] == []


def test_at_bats_cut_short_are_not_plate_appearances(query: Query) -> None:
    assert query(
        "select at_bat_number from baw_analytics.fct_pitches where game_pk = 823500 "
        "except select at_bat_number from baw_analytics.fct_plate_appearances "
        "where game_pk = 823500 order by 1"
    ) == [(24,), (25,)]


@pytest.mark.parametrize(
    ("column", "check", "published"),
    [
        ("description", "assert_every_description_is_classified", []),
        ("events", "assert_every_event_is_classified", [("fct_pitches",)]),
    ],
)
def test_unclassified_value_stops_what_depends_on_it(
    raw_tables: Path, tmp_path: Path, column: str, check: str, published: list[tuple[str]]
) -> None:
    shutil.copy(raw_tables, tmp_path / "ci.duckdb")
    with duckdb.connect(str(tmp_path / "ci.duckdb")) as connection:
        connection.execute(
            f"update baw_raw.statcast set {column} = 'something new' "
            "where game_pk = 823500 and at_bat_number = 1"
        )

    result = run_dbt(tmp_path, "build", "--target", "ci")

    assert result.returncode != 0
    assert f"FAIL 1 {check}" in result.stdout
    with duckdb.connect(str(tmp_path / "ci.duckdb"), read_only=True) as connection:
        assert (
            connection.execute(
                "select table_name from information_schema.tables where table_name like 'fct_%'"
            ).fetchall()
            == published
        )


def test_pitch_usage_is_a_share_of_every_pitch(query: Query) -> None:
    """The slider was thrown at one count only, but its share is of the pitches at every count."""
    rows = query(
        "select pitch_type, sum(pitches), sum(sum(pitches)) over () "
        "from baw_analytics.tbl_pitch_type_count "
        "where pitcher_id = 668964 and team_id = 121 and season = 2026 and game_type = 'R' "
        "and pitch_type != 'UN' group by 1 order by 1"
    )

    assert rows == [("FF", 47, 50), ("FS", 2, 50), ("SL", 1, 50)]


def test_team_game_has_the_official_score(query: Query) -> None:
    rows = query(
        "select game_pk, is_home, runs, runs_allowed, is_win from baw_analytics.tbl_team_game "
        "where game_pk in (823076, 823077, 823078) order by 1"
    )

    assert rows == [(823077, True, 2, 1, True), (823078, True, 1, 1, False)]


def test_official_scoring_rules(query: Query) -> None:
    rows = query(
        "select batter_id, event, is_at_bat from baw_analytics.fct_plate_appearances "
        "where game_pk = 823501 order by at_bat_number"
    )

    assert rows == [
        (1004, "strikeout", True),
        (1007, "hit_by_pitch", False),
        (1006, "field_error", False),
        (1008, "field_out", True),
        (1009, "field_error", False),
        (1010, "field_error", True),
    ]


def test_out_by_interference_is_not_a_batted_ball(query: Query) -> None:
    """Savant marks the pitch as in play, but the batter interfered with the catcher."""
    rows = query(
        "select description, result_code, is_strike, is_batted_ball, is_hard_hit "
        "from baw_analytics.fct_pitches where game_pk = 823501 and batter_id = 1008"
    )

    assert rows == [("blocked_ball", "X", False, False, False)]


def test_winners_and_unplayed_games(query: Query) -> None:
    rows = query(
        "select game_pk, is_completed, winning_team_id from baw_analytics.dim_game "
        "where game_date = date '2026-04-01' order by 1"
    )

    assert rows == [(823076, False, None), (823077, True, 146), (823078, True, None)]


def test_game_without_a_venue_is_kept(query: Query) -> None:
    rows = query("select game_pk from baw_analytics.dim_game where venue_id is null")

    assert rows == [(794238,)]


def test_dimensions_keep_their_details(query: Query) -> None:
    assert query("select distinct position_name, bats, throws from baw_analytics.dim_player") == [
        ("Shortstop", "S", "R")
    ]
    assert query(
        "select city, latitude, roof_type, center_distance from baw_analytics.dim_venue"
    ) == [("Toronto", 43.6, "Retractable", 400)]


def test_every_published_column_is_contracted_and_described(
    built: Built,
) -> None:
    manifest = json.loads((built[0] / "target/manifest.json").read_text())
    published = [
        node
        for node in manifest["nodes"].values()
        if node["resource_type"] == "model" and node["schema"] == "baw_analytics"
    ]

    assert len(published) == 11
    for model in published:
        assert model["contract"]["enforced"], model["name"]
        assert model["description"], model["name"]
        undescribed = [
            name for name, column in model["columns"].items() if not column["description"]
        ]
        assert undescribed == [], model["name"]


def test_descriptions_are_stored_with_the_tables(query: Query) -> None:
    assert query(
        "select count(*) from duckdb_columns() "
        "where schema_name = 'baw_analytics' and coalesce(comment, '') = ''"
    ) == [(0,)]


def test_pitch_without_its_game_stops_the_build(raw_tables: Path, tmp_path: Path) -> None:
    shutil.copy(raw_tables, tmp_path / "ci.duckdb")
    assert run_dbt(tmp_path, "build", "--target", "ci").returncode == 0
    with duckdb.connect(str(tmp_path / "ci.duckdb")) as connection:
        connection.execute("delete from baw_raw.games where game_pk = 831431")

    result = run_dbt(tmp_path, "build", "--target", "ci", "--full-refresh")

    assert result.returncode != 0
    with duckdb.connect(str(tmp_path / "ci.duckdb"), read_only=True) as connection:
        assert connection.execute(
            "select count(*) from baw_analytics.fct_pitches where game_pk = 831431"
        ).fetchall() == [(8,)]


def test_unknown_game_type_is_kept_and_only_warns(raw_tables: Path, tmp_path: Path) -> None:
    shutil.copy(raw_tables, tmp_path / "ci.duckdb")
    with duckdb.connect(str(tmp_path / "ci.duckdb")) as connection:
        for table in ("statcast", "games"):
            connection.execute(f"update baw_raw.{table} set game_type = 'X' where game_pk = 831431")

    result = run_dbt(tmp_path, "build", "--target", "ci")

    assert result.returncode == 0, result.stdout[-3000:]
    assert "WARN=3 ERROR=0" in result.stdout
    with duckdb.connect(str(tmp_path / "ci.duckdb"), read_only=True) as connection:
        assert connection.execute(
            "select g.game_type_name, count(*) from baw_analytics.fct_pitches as p "
            "join baw_analytics.dim_game as g using (game_pk) where p.game_type = 'X' group by 1"
        ).fetchall() == [("Other", 8)]


def test_models_are_published_only_where_they_belong(query: Query) -> None:
    rows = query(
        "select table_schema, table_name, table_type from information_schema.tables "
        "where table_schema not in ('baw_raw', 'baw_ops') order by all"
    )

    assert rows == [
        ("baw_analytics", "data_freshness", "BASE TABLE"),
        ("baw_analytics", "dim_game", "BASE TABLE"),
        ("baw_analytics", "dim_player", "BASE TABLE"),
        ("baw_analytics", "dim_team", "BASE TABLE"),
        ("baw_analytics", "dim_venue", "BASE TABLE"),
        ("baw_analytics", "fct_pitches", "BASE TABLE"),
        ("baw_analytics", "fct_plate_appearances", "BASE TABLE"),
        ("baw_analytics", "tbl_pitch_type_count", "BASE TABLE"),
        ("baw_analytics", "tbl_player_season", "BASE TABLE"),
        ("baw_analytics", "tbl_team_game", "BASE TABLE"),
        ("baw_analytics", "tbl_year_over_year", "BASE TABLE"),
        ("baw_intermediate", "int_pitch_flags", "VIEW"),
        ("baw_intermediate", "int_plate_appearances", "VIEW"),
        ("baw_intermediate", "pitch_descriptions", "BASE TABLE"),
        ("baw_intermediate", "plate_appearance_events", "BASE TABLE"),
        ("baw_staging", "stg_games", "VIEW"),
        ("baw_staging", "stg_players", "VIEW"),
        ("baw_staging", "stg_statcast", "VIEW"),
        ("baw_staging", "stg_teams", "VIEW"),
        ("baw_staging", "stg_venues", "VIEW"),
    ]


@pytest.mark.parametrize(
    "mart",
    ["tbl_pitch_type_count", "tbl_player_season", "tbl_team_game", "tbl_year_over_year"],
)
def test_empty_mart_is_noticed(built: Built, tmp_path: Path, mart: str) -> None:
    shutil.copy(built[0] / "ci.duckdb", tmp_path / "ci.duckdb")
    with duckdb.connect(str(tmp_path / "ci.duckdb")) as connection:
        connection.execute(f"delete from baw_analytics.{mart}")

    result = run_dbt(
        tmp_path, "test", "--target", "ci", "--select", "assert_marts_add_up_to_the_facts"
    )

    assert "FAIL 1 assert_marts_add_up_to_the_facts" in result.stdout


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(
            "update baw_raw.statcast set type = 'X' "
            "where game_pk = 823500 and at_bat_number = 4 and pitch_number = 1",
            id="in play before the last pitch",
        ),
        pytest.param(
            "update baw_intermediate.pitch_descriptions set is_strike = false "
            "where description = 'hit_into_play'",
            id="wrong seed",
        ),
    ],
)
def test_strikes_that_differ_from_savant_are_noticed(
    built: Built, tmp_path: Path, change: str
) -> None:
    shutil.copy(built[0] / "ci.duckdb", tmp_path / "ci.duckdb")
    with duckdb.connect(str(tmp_path / "ci.duckdb")) as connection:
        connection.execute(change)

    result = run_dbt(
        tmp_path, "test", "--target", "ci", "--select", "assert_strikes_agree_with_savant"
    )

    assert re.search(r"FAIL [1-9]\d* assert_strikes_agree_with_savant", result.stdout)


def test_snapshot_that_ends_too_early_fails(raw_tables: Path, tmp_path: Path) -> None:
    shutil.copy(raw_tables, tmp_path / "ci.duckdb")
    with duckdb.connect(str(tmp_path / "ci.duckdb")) as connection:
        connection.execute("delete from baw_raw.statcast where game_date = date '2026-10-28'")
        connection.execute("delete from baw_raw.games where official_date = date '2026-10-28'")

    result = run_dbt(tmp_path, "build", "--target", "ci")

    assert result.returncode != 0
    assert "FAIL 1 assert_snapshot_reaches_its_last_date" in result.stdout
    assert "ERROR=1 SKIP=0" in result.stdout


def test_dbt_and_the_pipeline_expect_the_same_last_date() -> None:
    project = yaml.safe_load((ROOT / "dbt_project.yml").read_text())

    assert project["vars"]["snapshot_through_date"] == SNAPSHOT_THROUGH_DATE.isoformat()
