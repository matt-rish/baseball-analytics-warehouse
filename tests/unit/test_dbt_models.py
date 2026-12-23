"""Builds the whole dbt project on the CI warehouse, and checks what it publishes."""

import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import duckdb
import pytest

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "tests"))

from ci_warehouse import GAMES, build  # noqa: E402
from test_dbt_project import run_dbt  # noqa: E402

Query = Callable[[str], list[tuple[Any, ...]]]


@pytest.fixture(scope="module")
def built(
    tmp_path_factory: pytest.TempPathFactory,
) -> tuple[Path, subprocess.CompletedProcess[str]]:
    folder = tmp_path_factory.mktemp("dbt")
    build(folder / "ci.duckdb")
    return folder, run_dbt(folder, "build", "--target", "ci")


@pytest.fixture(scope="module")
def query(built: tuple[Path, subprocess.CompletedProcess[str]]) -> Query:
    connection = duckdb.connect(str(built[0] / "ci.duckdb"), read_only=True)
    return lambda sql: connection.execute(sql).fetchall()


def test_project_builds_and_every_data_test_passes(
    built: tuple[Path, subprocess.CompletedProcess[str]],
) -> None:
    result = built[1]

    assert result.returncode == 0, result.stdout[-3000:]
    assert "WARN=0 ERROR=0 SKIP=0" in result.stdout


def test_every_game_type_reaches_the_fact(query: Query) -> None:
    rows = query("select game_type, count(*) from baw_analytics.fct_pitches group by 1")

    assert dict(rows) == {"E": 8, "S": 8, "R": 40, "A": 8, "F": 8, "D": 8, "L": 8, "W": 8}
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


def test_winners_and_unplayed_games(query: Query) -> None:
    rows = query(
        "select game_pk, is_completed, winning_team_id from baw_analytics.dim_game "
        "where game_date = date '2026-04-01' order by 1"
    )

    assert rows == [(823076, False, None), (823077, True, 146), (823078, True, None)]


def test_dimensions_keep_their_details(query: Query) -> None:
    assert query("select distinct position_name, bats, throws from baw_analytics.dim_player") == [
        ("Shortstop", "S", "R")
    ]
    assert query(
        "select city, latitude, roof_type, center_distance from baw_analytics.dim_venue"
    ) == [("Toronto", 43.6, "Retractable", 400)]


def test_every_published_column_is_contracted_and_described(
    built: tuple[Path, subprocess.CompletedProcess[str]],
) -> None:
    manifest = json.loads((built[0] / "target/manifest.json").read_text())
    published = [
        node
        for node in manifest["nodes"].values()
        if node["resource_type"] == "model" and node["schema"] == "baw_analytics"
    ]

    assert len(published) == 5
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


def test_pitch_without_its_game_stops_the_build(tmp_path: Path) -> None:
    build(tmp_path / "ci.duckdb")
    assert run_dbt(tmp_path, "build", "--target", "ci").returncode == 0
    with duckdb.connect(str(tmp_path / "ci.duckdb")) as connection:
        connection.execute("delete from baw_raw.games where game_pk = 831431")

    result = run_dbt(tmp_path, "build", "--target", "ci")

    assert result.returncode != 0
    with duckdb.connect(str(tmp_path / "ci.duckdb"), read_only=True) as connection:
        assert connection.execute(
            "select count(*) from baw_analytics.fct_pitches where game_pk = 831431"
        ).fetchall() == [(8,)]


def test_unknown_game_type_is_kept_and_only_warns(tmp_path: Path) -> None:
    build(tmp_path / "ci.duckdb")
    with duckdb.connect(str(tmp_path / "ci.duckdb")) as connection:
        for table in ("statcast", "games"):
            connection.execute(f"update baw_raw.{table} set game_type = 'X' where game_pk = 831431")

    result = run_dbt(tmp_path, "build", "--target", "ci")

    assert result.returncode == 0, result.stdout[-3000:]
    assert "WARN=2 ERROR=0" in result.stdout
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
        ("baw_analytics", "dim_game", "BASE TABLE"),
        ("baw_analytics", "dim_player", "BASE TABLE"),
        ("baw_analytics", "dim_team", "BASE TABLE"),
        ("baw_analytics", "dim_venue", "BASE TABLE"),
        ("baw_analytics", "fct_pitches", "BASE TABLE"),
        ("baw_staging", "stg_games", "VIEW"),
        ("baw_staging", "stg_players", "VIEW"),
        ("baw_staging", "stg_statcast", "VIEW"),
        ("baw_staging", "stg_teams", "VIEW"),
        ("baw_staging", "stg_venues", "VIEW"),
    ]
