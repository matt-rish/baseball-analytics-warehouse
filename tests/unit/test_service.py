from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import requests
from duckdb_warehouse import DuckDBWarehouse
from fakes import (
    GAME_PK,
    SAVANT_HEADER,
    FakeWeb,
    complete_game_csv,
    game,
    one_game,
    response,
)

from baw.ops import RunStatus
from baw.service import Pipeline, RunError, Skipped, months
from baw.sources import SAVANT_CSV_URL, MlbStats, Savant
from baw.store import LocalStore

FIRST, SECOND = date(2026, 4, 1), date(2026, 4, 2)


def two_days(url: str, params: dict[str, Any]) -> requests.Response:
    """One finished game on each of two days."""
    if url.endswith("/schedule"):
        games = [game(GAME_PK), game(GAME_PK + 1, official_date="2026-04-02")]
        return response({"dates": [{"games": games}]})
    if url == SAVANT_CSV_URL:
        day = params["game_date_gt"]
        return response(complete_game_csv(GAME_PK + (day == "2026-04-02"), day))
    return one_game(url, params)


def first_day_only(url: str, params: dict[str, Any]) -> requests.Response:
    if url.endswith("/schedule"):
        return response({"dates": [{"games": [game(GAME_PK)]}]})
    return two_days(url, params)


class Bench:
    """A pipeline whose sources can be changed between runs."""

    def __init__(self, root: Path) -> None:
        self.answers = two_days
        self.web = FakeWeb(lambda url, params: self.answers(url, params))
        self.warehouse = DuckDBWarehouse()
        times = (datetime(2026, 12, 22, tzinfo=UTC) + timedelta(minutes=n) for n in range(1000))
        client = self.web.client()
        self.pipeline = Pipeline(
            store=LocalStore(root),
            warehouse=self.warehouse,
            savant=Savant(client),
            mlb=MlbStats(client),
            clock=lambda: next(times),
        )

    def rows(self, sql: str) -> list[tuple[Any, ...]]:
        return self.warehouse.connection.execute(sql).fetchall()

    def change(self, sql: str) -> None:
        self.warehouse.connection.execute(sql)

    def history(self) -> list[tuple[Any, ...]]:
        return self.rows(
            "select operation, status, dates_changed "
            "from baw_ops.ingestion_runs order by recorded_at"
        )

    def load_tables(self) -> list[str]:
        tables = self.rows("select table_name from information_schema.tables")
        return [name for (name,) in tables if name.startswith("_load")]


@pytest.fixture
def bench(tmp_path: Path) -> Bench:
    return Bench(tmp_path)


def backfill(bench: Bench, **options: bool) -> list[Any]:
    return list(bench.pipeline.backfill(FIRST, SECOND, **options))


def test_backfill_publishes_pitches_with_their_origin(bench: Bench) -> None:
    [record] = backfill(bench)

    assert (record.status, record.pitches, record.dates_changed) == (RunStatus.PUBLISHED, 16, 2)
    rows = bench.rows(
        "select game_date, count(*), any_value(_run_id), any_value(_source_object) "
        "from baw_raw.statcast group by game_date order by game_date"
    )
    assert [(row[0], row[1], row[2]) for row in rows] == [
        (FIRST, 8, record.run_id),
        (SECOND, 8, record.run_id),
    ]
    assert all(Path(row[3]).exists() for row in rows)
    assert bench.rows("select count(*) from baw_raw.games") == [(2,)]
    assert bench.history() == [("backfill", "published", 2)]


def test_checks_join_to_the_outcome_they_led_to(bench: Bench) -> None:
    backfill(bench)

    assert bench.rows(
        "select count(*) from baw_ops.ingestion_reconciliation as c join baw_ops.ingestion_runs "
        "as r on r.run_id = c.run_id and r.operation = c.operation and r.recorded_at = c.checked_at"
    ) == [(12,)]


def test_load_tables_are_dropped_after_every_run(bench: Bench) -> None:
    [record] = backfill(bench)
    bench.pipeline.replay(record.run_id)
    bench.pipeline.reconcile(record.run_id)

    assert bench.load_tables() == []


def test_replay_changes_nothing_and_asks_no_source(bench: Bench) -> None:
    [record] = backfill(bench)
    before = bench.rows("select * from baw_raw.statcast order by all")
    asked = len(bench.web.requests)

    replayed = bench.pipeline.replay(record.run_id)

    assert (replayed.status, replayed.dates_changed) == (RunStatus.UNCHANGED, 0)
    assert len(bench.web.requests) == asked
    assert bench.rows("select * from baw_raw.statcast order by all") == before
    assert bench.history()[-1] == ("replay", "unchanged", 0)


def test_replay_repairs_only_the_damaged_date(bench: Bench) -> None:
    [record] = backfill(bench)
    bench.change("delete from baw_raw.statcast where game_date = date '2026-04-02'")
    kept = bench.rows("select * from baw_raw.statcast order by all")

    replayed = bench.pipeline.replay(record.run_id)

    assert (replayed.status, replayed.dates_changed) == (RunStatus.PUBLISHED, 1)
    assert (
        bench.rows(
            "select * from baw_raw.statcast where game_date = date '2026-04-01' order by all"
        )
        == kept
    )
    assert bench.rows("select count(*) from baw_raw.statcast") == [(16,)]


def test_replay_rebuilds_everything_from_an_empty_warehouse(bench: Bench) -> None:
    [record] = backfill(bench)
    for table in ("statcast", "games", "teams", "players", "venues"):
        bench.change(f"drop table baw_raw.{table}")

    assert bench.pipeline.replay(record.run_id).status is RunStatus.PUBLISHED

    assert bench.rows("select count(*) from baw_raw.statcast") == [(16,)]
    assert bench.rows("select count(*) from baw_raw.teams") == [(2,)]


def test_corrected_source_replaces_only_what_changed(bench: Bench) -> None:
    [first] = backfill(bench)

    def corrected(url: str, params: dict[str, Any]) -> requests.Response:
        reply = two_days(url, params)
        if url == SAVANT_CSV_URL and params["game_date_gt"] == "2026-04-02":
            return response(reply.text.replace('"foul"', '"foul_tip"'))
        return reply

    bench.answers = corrected
    [second] = backfill(bench, again=True)

    assert (second.status, second.dates_changed) == (RunStatus.PUBLISHED, 1)
    assert bench.rows(
        "select game_date, any_value(_run_id) from baw_raw.statcast group by 1 order by 1"
    ) == [(FIRST, first.run_id), (SECOND, second.run_id)]


def test_older_run_never_replaces_newer_data(bench: Bench) -> None:
    [older] = backfill(bench)

    def renamed(url: str, params: dict[str, Any]) -> requests.Response:
        reply = two_days(url, params)
        if url == SAVANT_CSV_URL:
            return response(reply.text.replace('"foul"', '"foul_tip"'))
        if url.endswith("/venues"):
            return response({"venues": [{"id": 14, "name": "New Name"}]})
        return reply

    bench.answers = renamed
    [newer] = backfill(bench, again=True)

    assert bench.pipeline.replay(older.run_id).status is RunStatus.UNCHANGED
    assert bench.rows("select distinct _run_id from baw_raw.statcast") == [(newer.run_id,)]
    assert bench.rows("select name from baw_raw.venues") == [("New Name",)]


def test_accepted_months_are_skipped_and_reported(bench: Bench) -> None:
    backfill(bench)

    assert backfill(bench) == [Skipped(FIRST, SECOND)]
    assert backfill(bench, again=True)[0].status is RunStatus.UNCHANGED


@pytest.mark.parametrize("status", ["rejected", "failed"])
def test_months_that_were_not_accepted_run_again(bench: Bench, status: str) -> None:
    backfill(bench)
    bench.change(f"update baw_ops.ingestion_runs set status = '{status}'")

    assert not isinstance(backfill(bench)[0], Skipped)


def test_partly_covered_range_runs_again(bench: Bench) -> None:
    backfill(bench)
    bench.change("update baw_ops.ingestion_runs set end_date = date '2026-04-01'")

    assert not isinstance(backfill(bench)[0], Skipped)


@pytest.mark.parametrize(
    ("start", "end"),
    [(date(2020, 12, 31), date(2021, 1, 1)), (date(2026, 10, 28), date(2026, 10, 29))],
)
def test_dates_outside_the_snapshot_are_refused(bench: Bench, start: date, end: date) -> None:
    with pytest.raises(ValueError, match="2021-01-01 to 2026-10-28"):
        list(bench.pipeline.backfill(start, end))


def test_rejected_run_publishes_nothing(bench: Bench) -> None:
    def cut_off(url: str, params: dict[str, Any]) -> requests.Response:
        reply = two_days(url, params)
        if url != SAVANT_CSV_URL:
            return reply
        return response("\n".join(reply.text.splitlines()[:-1]) + "\n")

    bench.answers = cut_off

    with pytest.raises(RunError, match="game_completeness"):
        backfill(bench)

    assert bench.rows("select count(*) from baw_raw.statcast") == [(0,)]
    assert bench.history() == [("backfill", "rejected", 0)]
    assert bench.load_tables() == []


@pytest.mark.parametrize("position", [1, 2, -1])
def test_failure_anywhere_in_a_publish_leaves_raw_unchanged(
    bench: Bench, monkeypatch: pytest.MonkeyPatch, position: int
) -> None:
    [record] = backfill(bench)
    bench.change("update baw_raw.statcast set description = 'damaged'")
    before = bench.rows("select * from baw_raw.statcast order by all")
    transactions = []
    run = DuckDBWarehouse.run_in_transaction

    def failing(self: DuckDBWarehouse, statements: list[str]) -> None:
        transactions.append(statements)
        broken = list(statements)
        broken.insert(position, "insert into missing_table values (1)")
        run(self, broken)

    monkeypatch.setattr(DuckDBWarehouse, "run_in_transaction", failing)

    with pytest.raises(RunError, match="was not published"):
        bench.pipeline.replay(record.run_id)

    assert len(transactions) == 1
    assert "baw_ops.ingestion_runs" in transactions[0][-1]
    assert bench.rows("select * from baw_raw.statcast order by all") == before
    assert bench.history()[-1] == ("replay", "failed", 0)


def interrupt(monkeypatch: pytest.MonkeyPatch, method: str, action: Callable[[], object]) -> None:
    """Do something else once, just before the pipeline's next call to a warehouse method."""
    original = getattr(DuckDBWarehouse, method)
    pending = [action]

    def interrupted(self: DuckDBWarehouse, *args: Any, **options: Any) -> Any:
        if pending:
            pending.pop()()
        return original(self, *args, **options)

    monkeypatch.setattr(DuckDBWarehouse, method, interrupted)


def test_newer_data_published_meanwhile_is_kept(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    [older] = backfill(bench)
    bench.change("update baw_raw.statcast set description = 'damaged'")

    def newer_run_commits() -> None:
        bench.change(
            "update baw_raw.statcast set description = 'newer', "
            "_extracted_at = timestamptz '2027-01-01 00:00:00+00'"
        )

    interrupt(monkeypatch, "run_in_transaction", newer_run_commits)

    with pytest.raises(RunError, match="later extraction"):
        bench.pipeline.replay(older.run_id)

    assert bench.rows("select distinct description from baw_raw.statcast") == [("newer",)]


def test_another_command_on_the_same_run_does_no_harm(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    [record] = backfill(bench)
    bench.change("delete from baw_raw.statcast where game_date = date '2026-04-02'")
    interrupt(monkeypatch, "run_in_transaction", lambda: bench.pipeline.reconcile(record.run_id))

    assert bench.pipeline.replay(record.run_id).status is RunStatus.PUBLISHED

    assert bench.rows("select count(*) from baw_raw.statcast") == [(16,)]


def test_replay_repairs_repeated_rows(bench: Bench) -> None:
    [record] = backfill(bench)
    for table in ("statcast", "players", "teams"):
        bench.change(f"insert into baw_raw.{table} select * from baw_raw.{table}")

    replayed = bench.pipeline.replay(record.run_id)

    assert (replayed.status, replayed.dates_changed) == (RunStatus.PUBLISHED, 2)
    assert bench.rows("select count(*) from baw_raw.statcast") == [(16,)]
    assert bench.rows("select count(*), count(distinct player_id) from baw_raw.players") == [
        (12, 12)
    ]
    assert bench.rows("select count(*) from baw_raw.teams") == [(2,)]


def test_only_changed_reference_rows_are_replaced(bench: Bench) -> None:
    [record] = backfill(bench)
    bench.change(
        "insert into baw_raw.teams (team_id, season, name, _run_id, _extracted_at) "
        "values (999, 2021, 'Elsewhere', 'other', timestamptz '2020-01-01 00:00:00+00')"
    )
    bench.change("update baw_raw.teams set _run_id = 'untouched'")
    bench.change("update baw_raw.teams set name = 'Damaged' where team_id = 115")

    bench.pipeline.replay(record.run_id)

    assert bench.rows("select team_id, name, _run_id from baw_raw.teams order by team_id") == [
        (115, "115", record.run_id),
        (141, "141", "untouched"),
        (999, "Elsewhere", "untouched"),
    ]


def test_newer_reference_row_survives_an_older_repair(bench: Bench) -> None:
    [record] = backfill(bench)
    bench.change("delete from baw_raw.teams where team_id = 115")
    bench.change(
        "update baw_raw.teams set name = 'Newer', "
        "_extracted_at = timestamptz '2027-01-01 00:00:00+00' where team_id = 141"
    )

    bench.pipeline.replay(record.run_id)

    assert bench.rows("select team_id, name from baw_raw.teams order by team_id") == [
        (115, "115"),
        (141, "Newer"),
    ]


def test_older_run_can_repair_a_date_beside_newer_data(bench: Bench) -> None:
    [record] = backfill(bench)
    bench.change("update baw_raw.statcast set description = 'damaged'")
    bench.change(
        "update baw_raw.statcast set _extracted_at = timestamptz '2027-01-01 00:00:00+00' "
        "where game_date = date '2026-04-02'"
    )

    replayed = bench.pipeline.replay(record.run_id)

    assert (replayed.status, replayed.dates_changed) == (RunStatus.PUBLISHED, 1)
    assert bench.rows(
        "select game_date from baw_raw.statcast where description = 'damaged' group by 1"
    ) == [(SECOND,)]


def test_newer_reference_row_published_meanwhile_is_kept(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    [record] = backfill(bench)
    bench.change("update baw_raw.teams set name = 'Damaged' where team_id = 141")

    def newer_run_commits() -> None:
        bench.change(
            "update baw_raw.teams set name = 'Newer', "
            "_extracted_at = timestamptz '2027-01-01 00:00:00+00' where team_id = 141"
        )

    interrupt(monkeypatch, "run_in_transaction", newer_run_commits)

    bench.pipeline.replay(record.run_id)

    assert bench.rows("select name from baw_raw.teams where team_id = 141") == [("Newer",)]


def test_other_seasons_of_a_team_are_left_alone(bench: Bench) -> None:
    [record] = backfill(bench)
    bench.change(
        "insert into baw_raw.teams (team_id, season, name, _extracted_at) "
        "values (141, 2021, 'Earlier', timestamptz '2020-01-01 00:00:00+00')"
    )
    bench.change("update baw_raw.teams set name = 'Damaged' where team_id = 141 and season = 2026")

    replayed = bench.pipeline.replay(record.run_id)

    assert replayed.detail == "references updated: 1 teams"
    assert bench.rows(
        "select season, name from baw_raw.teams where team_id = 141 order by season"
    ) == [(2021, "Earlier"), (2026, "141")]


def test_each_range_leaves_the_others_alone(bench: Bench) -> None:
    [first] = bench.pipeline.backfill(FIRST, FIRST)
    [second] = bench.pipeline.backfill(SECOND, SECOND)

    assert (first.dates_changed, second.dates_changed) == (1, 1)
    assert bench.rows("select count(*) from baw_raw.statcast") == [(16,)]
    assert bench.rows("select count(*) from baw_raw.games") == [(2,)]
    assert bench.pipeline.replay(first.run_id).status is RunStatus.UNCHANGED


def test_game_dropped_from_the_schedule_is_removed(bench: Bench) -> None:
    def with_extra_game(url: str, params: dict[str, Any]) -> requests.Response:
        if not url.endswith("/schedule"):
            return two_days(url, params)
        games = two_days(url, params).json()["dates"][0]["games"]
        cancelled = game(7, code="C", status="Cancelled")
        return response({"dates": [{"games": [*games, cancelled]}]})

    bench.answers = with_extra_game
    backfill(bench)
    bench.answers = two_days
    [second] = backfill(bench, again=True)

    assert (second.status, second.dates_changed) == (RunStatus.PUBLISHED, 0)
    assert bench.rows("select game_pk from baw_raw.games order by 1") == [
        (GAME_PK,),
        (GAME_PK + 1,),
    ]


def test_unclear_commit_keeps_the_original_error(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    run, query = DuckDBWarehouse.run_in_transaction, DuckDBWarehouse.query
    connected = True

    def lost_reply(self: DuckDBWarehouse, statements: list[str]) -> None:
        nonlocal connected
        run(self, statements)
        connected = False
        raise ConnectionError("no reply to the commit")

    def offline(self: DuckDBWarehouse, sql: str) -> list[dict[str, Any]]:
        if not connected:
            raise ConnectionError("still offline")
        return query(self, sql)

    monkeypatch.setattr(DuckDBWarehouse, "run_in_transaction", lost_reply)
    monkeypatch.setattr(DuckDBWarehouse, "query", offline)

    with pytest.raises(RunError, match="may have been published.*no reply to the commit"):
        backfill(bench)

    assert bench.history() == [("backfill", "published", 2)]


def test_commit_that_reports_an_error_is_not_recorded_as_failed(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = DuckDBWarehouse.run_in_transaction

    def lost_reply(self: DuckDBWarehouse, statements: list[str]) -> None:
        run(self, statements)
        raise ConnectionError("no reply")

    monkeypatch.setattr(DuckDBWarehouse, "run_in_transaction", lost_reply)

    [record] = backfill(bench)

    assert record.status is RunStatus.PUBLISHED
    assert bench.history() == [("backfill", "published", 2)]


def test_original_error_is_shown_when_it_cannot_be_recorded(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    bench.pipeline.prepare()

    def broken(self: DuckDBWarehouse, *args: object) -> None:
        raise ConnectionError("history is unavailable")

    monkeypatch.setattr(DuckDBWarehouse, "load", broken)
    monkeypatch.setattr(DuckDBWarehouse, "append", broken)
    monkeypatch.setattr(DuckDBWarehouse, "drop_table", broken)

    with pytest.raises(RunError, match="was not published.*could not be recorded"):
        backfill(bench)


def test_failed_extraction_is_recorded(bench: Bench) -> None:
    def empty(url: str, params: dict[str, Any]) -> requests.Response:
        return response(SAVANT_HEADER) if url == SAVANT_CSV_URL else two_days(url, params)

    bench.answers = empty

    with pytest.raises(RunError, match="was not extracted"):
        backfill(bench)

    assert bench.rows("select status, manifest_uri, pitches from baw_ops.ingestion_runs") == [
        ("failed", None, None)
    ]


def test_published_date_cannot_vanish(bench: Bench) -> None:
    backfill(bench)
    bench.answers = first_day_only

    with pytest.raises(RunError, match="already published: 2026-04-02"):
        backfill(bench, again=True)

    assert bench.rows("select count(*) from baw_raw.statcast") == [(16,)]
    assert bench.history()[-1] == ("backfill", "rejected", 0)


def test_older_run_may_lack_dates_that_a_newer_run_added(bench: Bench) -> None:
    bench.answers = first_day_only
    [older] = backfill(bench)
    bench.answers = two_days
    [newer] = backfill(bench, again=True)

    assert newer.dates_changed == 1
    assert bench.pipeline.replay(older.run_id).status is RunStatus.UNCHANGED


def test_reconcile_checks_without_publishing(bench: Bench) -> None:
    [record] = backfill(bench)
    bench.change("delete from baw_raw.statcast")

    results = bench.pipeline.reconcile(record.run_id)

    assert len(results) == 12
    assert bench.rows("select count(*) from baw_raw.statcast") == [(0,)]
    assert bench.rows(
        "select distinct operation from baw_ops.ingestion_reconciliation order by 1"
    ) == [("backfill",), ("reconcile",)]


def test_freshness_reports_the_last_published_date(bench: Bench) -> None:
    assert bench.pipeline.freshness().through_date is None

    backfill(bench)
    state = bench.pipeline.freshness()

    assert (state.through_date, state.pitches, state.is_complete) == (SECOND, 16, False)

    bench.change("update baw_raw.statcast set game_date = date '2026-10-28'")
    assert bench.pipeline.freshness().is_complete


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        ("2026-04-01", "2026-04-01", [("2026-04-01", "2026-04-01")]),
        (
            "2025-11-15",
            "2026-02-03",
            [
                ("2025-11-15", "2025-11-30"),
                ("2025-12-01", "2025-12-31"),
                ("2026-01-01", "2026-01-31"),
                ("2026-02-01", "2026-02-03"),
            ],
        ),
    ],
)
def test_ranges_split_at_month_ends(start: str, end: str, expected: list[tuple[str, str]]) -> None:
    pieces: Iterator[tuple[date, date]] = months(date.fromisoformat(start), date.fromisoformat(end))

    assert [(str(first), str(last)) for first, last in pieces] == expected
