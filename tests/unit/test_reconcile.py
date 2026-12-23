from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
import requests
from duckdb_warehouse import DuckDBWarehouse
from fakes import (
    GAME_PK,
    SAVANT_HEADER,
    FakeWeb,
    add_column,
    complete_game_csv,
    one_game,
    response,
)

from baw.extract import extract
from baw.load import ENTITY_SCHEMAS, StagedRun, load_run
from baw.reconcile import (
    CheckResult,
    ReconciliationError,
    Status,
    reconcile,
    require_publishable,
)
from baw.sources import SAVANT_CSV_URL, MlbStats, Savant
from baw.store import LocalStore

DAY = date(2026, 4, 1)

Answer = Callable[[str, dict[str, Any]], requests.Response]


@dataclass
class Run:
    staged: StagedRun
    store: LocalStore
    warehouse: DuckDBWarehouse

    def table(self, entity: str) -> str:
        return self.staged.tables[entity]

    def change(self, sql: str, entity: str = "statcast") -> None:
        self.warehouse.connection.execute(sql.format(table=self.table(entity)))

    def problems(self) -> dict[str, CheckResult]:
        results = reconcile(self.staged, self.store, self.warehouse)
        return {result.name: result for result in results if result.status is not Status.PASSED}


def load(root: Path, answers: Answer = one_game) -> Run:
    client = FakeWeb(answers).client()
    store = LocalStore(root)
    manifest = extract(
        DAY,
        DAY,
        run_id="run_one",
        created_at=datetime(2026, 12, 22, tzinfo=UTC),
        savant=Savant(client),
        mlb=MlbStats(client),
        store=store,
    )
    warehouse = DuckDBWarehouse()
    staged = StagedRun.of(manifest)
    load_run(staged, store, warehouse)
    return Run(staged, store, warehouse)


@pytest.fixture
def run(tmp_path: Path) -> Run:
    return load(tmp_path)


def test_complete_run_passes_every_check(run: Run) -> None:
    results = reconcile(run.staged, run.store, run.warehouse)

    assert [result.name for result in results if result.status is not Status.PASSED] == []
    assert len(results) == 12
    require_publishable(results)


def test_run_is_loaded_into_expiring_tables_of_its_own(run: Run) -> None:
    assert set(run.warehouse.lifetimes) == {run.table(entity) for entity in ENTITY_SCHEMAS}
    assert set(run.warehouse.lifetimes.values()) == {timedelta(days=7)}


def test_checks_only_read(run: Run) -> None:
    run.problems()

    assert run.warehouse.queries
    assert all(sql.split()[0] in ("select", "with") for sql in run.warehouse.queries)


def test_changed_object_is_caught(run: Run) -> None:
    path = Path(run.store.uri("runs/run_one/venues/data.parquet"))
    path.write_bytes(path.read_bytes() + b"x")

    problems = run.problems()

    assert set(problems) == {"object_checksum"}
    assert "runs/run_one/venues/data.parquet" in problems["object_checksum"].detail


def test_missing_object_does_not_stop_the_other_checks(run: Run) -> None:
    Path(run.store.uri("runs/run_one/venues/data.parquet")).unlink()
    run.change("delete from {table}", "venues")

    problems = run.problems()

    assert "venues/data.parquet is missing" in problems["object_checksum"].detail
    assert {"row_count", "reference_coverage"} <= set(problems)


def test_two_commands_never_share_load_tables(run: Run) -> None:
    other = StagedRun.of(run.staged.manifest)
    load_run(other, run.store, run.warehouse)
    run.change("delete from {table}")

    assert set(other.tables.values()).isdisjoint(run.staged.tables.values())
    assert all(
        result.status is Status.PASSED for result in reconcile(other, run.store, run.warehouse)
    )


@pytest.mark.parametrize(
    ("entity", "sql", "check", "detail"),
    [
        (
            "players",
            "insert into {table} (player_id, full_name) values (1, 'Extra')",
            "row_count",
            "players 13 of 12",
        ),
        ("venues", "update {table} set venue_id = null", "required_values", "venues.venue_id 1"),
        ("games", "update {table} set status_code = null", "required_values", "games.status_code"),
        ("statcast", "update {table} set game_type = null", "required_values", "game_type 8"),
        (
            "statcast",
            "insert into {table} select * from {table} limit 1",
            "duplicate_keys",
            f"statcast game_pk={GAME_PK}",
        ),
        (
            "games",
            "insert into {table} (game_pk, status_code) values (7, 'F')",
            "game_coverage",
            "no pitches for game 7",
        ),
        ("games", "delete from {table}", "game_coverage", f"no game {GAME_PK}"),
        (
            "statcast",
            "update {table} set events = null where at_bat_number = 1",
            "terminal_plate_appearance",
            "at_bat_number=1",
        ),
        (
            "statcast",
            "update {table} set events = 'walk' where at_bat_number = 1",
            "terminal_plate_appearance",
            "at_bat_number=1",
        ),
        (
            "players",
            "delete from {table} where player_id = 668964",
            "reference_coverage",
            "player 668964",
        ),
        (
            "players",
            "delete from {table} where player_id = 682626",
            "reference_coverage",
            "player 682626",
        ),
        (
            "teams",
            "update {table} set season = 2025 where team_id = 141",
            "reference_coverage",
            "team 141 in 2026",
        ),
        ("venues", "delete from {table}", "reference_coverage", "venue 14"),
    ],
)
def test_bad_data_blocks_publishing(
    run: Run, entity: str, sql: str, check: str, detail: str
) -> None:
    run.change(sql, entity)

    problem = run.problems()[check]

    assert problem.status is Status.FAILED
    assert detail in problem.detail
    with pytest.raises(ReconciliationError, match=check):
        require_publishable([problem])


@pytest.mark.parametrize(
    ("entity", "sql", "detail"),
    [
        ("statcast", "delete from {table} where at_bat_number = 1", "1 of 2 at-bats"),
        (
            "statcast",
            "delete from {table} where at_bat_number = 1 and pitch_number = 1",
            "1 at-bats short of pitches",
        ),
        ("statcast", "update {table} set post_home_score = 0", "score 1-0 instead of 1-1"),
        ("statcast", "update {table} set post_home_score = null", "score 1-None instead of 1-1"),
        ("statcast", "update {table} set inning = 9", "18 of 22 half-innings"),
        ("statcast", "update {table} set inning_topbot = 'Top'", "21 of 22 half-innings"),
        ("games", "update {table} set away_hits = 3", "hits 0-0 instead of 3-0"),
        ("games", "update {table} set home_score = null", "score 1-1 instead of 1-None"),
        ("games", "update {table} set last_inning = null", "22 of None half-innings"),
    ],
)
def test_partly_missing_game_blocks_publishing(
    run: Run, entity: str, sql: str, detail: str
) -> None:
    run.change(sql, entity)

    problem = run.problems()["game_completeness"]

    assert problem.status is Status.FAILED
    assert f"game {GAME_PK}" in problem.detail
    assert detail in problem.detail


def test_scores_missing_on_both_sides_do_not_match(run: Run) -> None:
    run.change("update {table} set post_away_score = null, post_home_score = null")
    run.change("update {table} set away_score = null, home_score = null", "games")

    assert run.problems()["game_completeness"].status is Status.FAILED


def test_hits_are_counted_for_the_team_at_bat(run: Run) -> None:
    run.change("update {table} set events = 'double' where events is not null")
    run.change("update {table} set home_hits = 2", "games")

    assert run.problems() == {}


def test_partly_missing_preseason_game_only_warns(run: Run) -> None:
    run.change("update {table} set game_type = 'S'", "games")
    run.change("delete from {table} where at_bat_number = 1")

    assert run.problems()["game_completeness"].status is Status.WARNED


def test_cancelled_game_needs_no_pitches(run: Run) -> None:
    run.change("insert into {table} (game_pk, status_code) values (7, 'C')", "games")

    assert "game_coverage" not in run.problems()


def test_preseason_plate_appearance_without_a_result_only_warns(run: Run) -> None:
    run.change("update {table} set game_type = 'S'")
    run.change("update {table} set events = null where at_bat_number = 1")

    problems = run.problems()

    assert problems["terminal_plate_appearance"].status is Status.WARNED
    require_publishable(problems.values())


def test_at_bat_cut_short_by_the_third_out_needs_no_result(run: Run) -> None:
    """A runner put out on the bases can end the inning before the batter finishes."""
    run.change("update {table} set events = null where at_bat_number = 2")

    assert run.problems() == {}


def test_each_half_inning_may_end_without_a_result(run: Run) -> None:
    run.change("update {table} set inning_topbot = 'Top', events = null where at_bat_number = 1")

    assert run.problems() == {}


def test_result_before_the_last_pitch_blocks_publishing(run: Run) -> None:
    run.change("update {table} set events = null where at_bat_number = 1")
    run.change("update {table} set events = 'walk' where at_bat_number = 1 and pitch_number = 2")

    assert run.problems()["terminal_plate_appearance"].status is Status.FAILED


def test_blocking_plate_appearance_is_not_hidden_by_preseason_ones(run: Run) -> None:
    run.change("update {table} set events = 'walk' where at_bat_number = 2")
    run.change("update {table} set events = null, game_type = 'E' where at_bat_number = 1")

    problem = run.problems()["terminal_plate_appearance"]

    assert problem.status is Status.FAILED
    assert problem.detail.startswith("1 plate appearances")
    assert "game_type=R" in problem.detail


def test_new_game_type_is_kept_and_reported(run: Run) -> None:
    run.change("update {table} set game_type = 'X'")

    problems = run.problems()

    assert problems["game_types"].status is Status.WARNED
    assert "X" in problems["game_types"].detail
    require_publishable(problems.values())


def test_new_source_column_is_reported_and_left_out(tmp_path: Path) -> None:
    def with_new_column(url: str, params: dict[str, Any]) -> requests.Response:
        return (
            response(add_column(complete_game_csv()))
            if url == SAVANT_CSV_URL
            else one_game(url, params)
        )

    run = load(tmp_path, with_new_column)

    assert run.problems()["source_schema"].status is Status.WARNED
    columns = run.warehouse.connection.table(run.table("statcast")).columns
    assert columns == ENTITY_SCHEMAS["statcast"].names


def test_run_without_finished_games_only_warns(tmp_path: Path) -> None:
    def no_games(url: str, params: dict[str, Any]) -> requests.Response:
        if url.endswith("/schedule"):
            return response({"dates": []})
        return response(SAVANT_HEADER) if url == SAVANT_CSV_URL else one_game(url, params)

    problems = load(tmp_path, no_games).problems()

    assert set(problems) == {"game_coverage"}
    assert problems["game_coverage"].status is Status.WARNED
    assert "no finished games" in problems["game_coverage"].detail


def test_long_lists_are_shortened(run: Run) -> None:
    for number in range(1, 9):
        run.change(f"insert into {{table}} (game_pk, status_code) values ({number}, 'F')", "games")

    detail = run.problems()["game_coverage"].detail

    assert detail.startswith("8 games missing on one side: ")
    assert detail.endswith("; ...")
    assert detail.count("no pitches") == 5


def test_wrong_column_type_cannot_be_loaded(run: Run) -> None:
    table = run.table("venues")
    run.warehouse.drop_table(table)
    run.warehouse.create_table(table, pa.schema([pa.field("venue_id", pa.string())]))

    with pytest.raises(TypeError, match="venue_id"):
        run.warehouse.load(table, [run.store.uri("runs/run_one/venues/data.parquet")])
