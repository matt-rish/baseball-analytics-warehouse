"""The facts replace only the dates they are given."""

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import duckdb
import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))

from ci_warehouse import build  # noqa: E402
from test_dbt_project import run_dbt  # noqa: E402

FACTS = ("fct_pitches", "fct_plate_appearances")


class Warehouse:
    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def run_dbt(self, *args: str) -> subprocess.CompletedProcess[str]:
        return run_dbt(self._folder, *args)

    def dbt(self, *args: str) -> subprocess.CompletedProcess[str]:
        return self.run_dbt("build", "--target", "ci", *args)

    def dbt_for(self, start: str, end: str, *args: str) -> subprocess.CompletedProcess[str]:
        return self.dbt("--vars", f"{{start_date: {start}, end_date: {end}}}", *args)

    def run(self, sql: str) -> list[tuple[Any, ...]]:
        with duckdb.connect(str(self._folder / "ci.duckdb")) as connection:
            return connection.execute(sql).fetchall()

    def rows(self, fact: str, where: str = "true") -> list[tuple[Any, ...]]:
        return self.run(f"select * from baw_analytics.{fact} where {where} order by all")


@pytest.fixture(scope="module")
def first_build(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("first_build")
    build(folder / "ci.duckdb")
    assert Warehouse(folder).dbt().returncode == 0
    return folder


@pytest.fixture
def warehouse(first_build: Path, tmp_path: Path) -> Warehouse:
    """A copy of the first build, so that a test can change it."""
    shutil.copytree(first_build, tmp_path, dirs_exist_ok=True)
    return Warehouse(tmp_path)


def test_only_the_given_dates_are_replaced(warehouse: Warehouse) -> None:
    before = {fact: warehouse.rows(fact) for fact in FACTS}
    for fact in FACTS:
        warehouse.run(f"update baw_analytics.{fact} set play_description = 'damaged'")

    result = warehouse.dbt_for("2026-04-01", "2026-04-02", "--select", *FACTS)

    assert result.returncode == 0, result.stdout[-3000:]
    wanted = "game_date between date '2026-04-01' and date '2026-04-02'"
    for fact in FACTS:
        repaired = warehouse.rows(fact, wanted)
        assert repaired and set(repaired) <= set(before[fact])
        others = warehouse.run(
            f"select distinct play_description from baw_analytics.{fact} where not ({wanted})"
        )
        assert others == [("damaged",)]


def test_building_the_same_dates_again_changes_nothing(warehouse: Warehouse) -> None:
    before = {fact: warehouse.rows(fact) for fact in FACTS}

    result = warehouse.dbt_for("2021-01-01", "2026-12-31")

    assert result.returncode == 0, result.stdout[-3000:]
    assert {fact: warehouse.rows(fact) for fact in FACTS} == before


@pytest.mark.parametrize("args", [(), ("--vars", "{start_date: 2026-04-01}")])
def test_later_builds_need_dates(warehouse: Warehouse, args: tuple[str, ...]) -> None:
    result = warehouse.dbt(*args)

    assert result.returncode != 0
    assert "Give the dates to replace" in result.stdout


def test_full_refresh_needs_no_dates(warehouse: Warehouse) -> None:
    before = {fact: warehouse.rows(fact) for fact in FACTS}
    warehouse.run("delete from baw_analytics.fct_pitches")

    assert warehouse.dbt("--full-refresh").returncode == 0

    assert {fact: warehouse.rows(fact) for fact in FACTS} == before


def test_published_date_that_was_not_built_is_noticed(warehouse: Warehouse) -> None:
    for fact in FACTS:
        warehouse.run(f"delete from baw_analytics.{fact} where game_date = date '2026-10-28'")

    result = warehouse.dbt_for("2026-04-01", "2026-04-01")

    assert result.returncode != 0
    assert "FAIL 1 assert_no_pitch_is_lost" in result.stdout


def test_date_without_rows_any_more_is_emptied(warehouse: Warehouse) -> None:
    warehouse.run(
        "delete from baw_raw.games where game_pk in "
        "(select game_pk from baw_raw.statcast where game_date = date '2026-04-01')"
    )
    warehouse.run("delete from baw_raw.statcast where game_date = date '2026-04-01'")

    result = warehouse.dbt_for("2026-04-01", "2026-04-01")

    assert result.returncode == 0, result.stdout[-3000:]
    for fact in FACTS:
        assert warehouse.rows(fact, "game_date = date '2026-04-01'") == []
        assert warehouse.rows(fact) != []


@pytest.mark.parametrize(
    ("change", "failure"),
    [
        ("release_speed = 99.9", "assert_pitches_are_current"),
        ("launch_speed = 99.9", "assert_plate_appearances_are_current"),
    ],
)
def test_change_outside_the_given_dates_is_noticed(
    warehouse: Warehouse, change: str, failure: str
) -> None:
    warehouse.run(f"update baw_raw.statcast set {change} where game_date = date '2026-06-01'")

    result = warehouse.dbt_for("2026-04-01", "2026-04-01")

    assert result.returncode != 0
    assert failure in result.stdout[result.stdout.index("ERROR]: in test") :]


@pytest.mark.parametrize(
    ("fact", "flag", "failure"),
    [
        ("fct_pitches", "is_whiff", "assert_pitches_are_current"),
        ("fct_plate_appearances", "is_at_bat", "assert_plate_appearances_are_current"),
    ],
)
def test_facts_from_before_a_new_rule_are_noticed(
    warehouse: Warehouse, fact: str, flag: str, failure: str
) -> None:
    warehouse.run(
        f"update baw_analytics.{fact} set {flag} = not {flag} where game_date = date '2026-06-01'"
    )

    result = warehouse.dbt_for("2026-04-01", "2026-04-01")

    assert result.returncode != 0
    assert failure in result.stdout[result.stdout.index("ERROR]: in test") :]


def test_docs_need_no_dates(warehouse: Warehouse) -> None:
    result = warehouse.run_dbt("docs", "generate", "--target", "ci")

    assert result.returncode == 0, result.stdout[-3000:]


def test_only_preseason_games_may_lack_a_venue(warehouse: Warehouse) -> None:
    warehouse.run("update baw_raw.games set venue_id = null where game_type = 'W'")

    result = warehouse.dbt("--select", "dim_game")

    assert result.returncode != 0
    assert "FAIL 1 not_null_dim_game_venue_id" in result.stdout


def test_dates_in_the_wrong_order_are_refused(warehouse: Warehouse) -> None:
    result = warehouse.dbt_for("2026-04-02", "2026-04-01")

    assert result.returncode != 0
    assert "start_date 2026-04-02 is after end_date 2026-04-01" in result.stdout


def test_corrected_source_reaches_the_facts(warehouse: Warehouse) -> None:
    warehouse.run(
        "update baw_raw.statcast set events = 'triple' where game_pk = 823500 and events = 'double'"
    )

    result = warehouse.dbt_for("2026-06-01", "2026-06-01")

    assert result.returncode == 0, result.stdout[-3000:]
    assert warehouse.run(
        "select event, total_bases from baw_analytics.fct_plate_appearances "
        "where plate_appearance_key = '823500-2'"
    ) == [("triple", 3)]


def bigquery_settings(folder: Path, *args: str) -> dict[str, dict[str, Any]]:
    """Read the settings of the facts for BigQuery, which needs no connection."""
    result = run_dbt(folder, "parse", "--target", "dev", *args, GCP_PROJECT_DEV="made-up-project")
    assert result.returncode == 0, result.stdout[-3000:]
    nodes = json.loads((folder / "target/manifest.json").read_text())["nodes"]
    return {fact: nodes[f"model.baw.{fact}"]["config"] for fact in FACTS}


def test_bigquery_replaces_every_date_in_the_range(tmp_path: Path) -> None:
    dates = "{start_date: 2026-02-27, end_date: 2026-03-02}"

    for settings in bigquery_settings(tmp_path, "--vars", dates).values():
        assert settings["incremental_strategy"] == "insert_overwrite"
        assert settings["partition_by"] == {"field": "game_date", "data_type": "date"}
        assert settings["partitions"] == [
            "date '2026-02-27'",
            "date '2026-02-28'",
            "date '2026-03-01'",
            "date '2026-03-02'",
        ]
        assert settings["on_schema_change"] == "fail"
