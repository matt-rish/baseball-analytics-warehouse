from datetime import UTC, date, datetime

from duckdb_warehouse import DuckDBWarehouse

from baw.ops import (
    Operation,
    RunRecord,
    RunStatus,
    create_ops_tables,
    record_checks,
    record_run,
)
from baw.reconcile import CheckResult, Status

NOW = datetime(2026, 12, 22, 21, 5, tzinfo=UTC)


def test_every_outcome_of_a_run_is_kept() -> None:
    warehouse = DuckDBWarehouse()
    create_ops_tables(warehouse)
    outcomes = [
        (Operation.BACKFILL, RunStatus.PUBLISHED, 30),
        (Operation.REPLAY, RunStatus.UNCHANGED, 0),
    ]

    for operation, status, dates_changed in outcomes:
        record_run(
            warehouse,
            RunRecord(
                run_id="run_one",
                operation=operation,
                status=status,
                start_date=date(2026, 4, 1),
                end_date=date(2026, 4, 30),
                manifest_uri="gs://example/runs/run_one/manifest.json",
                pitches=120_000,
                dates_changed=dates_changed,
                detail="",
                recorded_at=NOW,
            ),
        )
    create_ops_tables(warehouse)

    rows = warehouse.query("select * from baw_ops.ingestion_runs order by operation")
    assert [(row["operation"], row["status"], row["dates_changed"]) for row in rows] == [
        ("backfill", "published", 30),
        ("replay", "unchanged", 0),
    ]
    assert rows[0]["start_date"] == date(2026, 4, 1)
    assert rows[0]["recorded_at"] == NOW


def test_run_that_failed_before_its_manifest_is_recorded() -> None:
    warehouse = DuckDBWarehouse()
    create_ops_tables(warehouse)

    record_run(
        warehouse,
        RunRecord(
            run_id="run_one",
            operation=Operation.BACKFILL,
            status=RunStatus.FAILED,
            start_date=date(2026, 4, 1),
            end_date=date(2026, 4, 30),
            manifest_uri=None,
            pitches=None,
            dates_changed=0,
            detail="Savant returned no pitches for 2026-04-01",
            recorded_at=NOW,
        ),
    )

    [row] = warehouse.query("select * from baw_ops.ingestion_runs")
    assert (row["status"], row["manifest_uri"], row["pitches"]) == ("failed", None, None)


def test_checks_are_tied_to_the_operation_that_ran_them() -> None:
    warehouse = DuckDBWarehouse()
    create_ops_tables(warehouse)

    record_checks(
        warehouse, "run_one", Operation.BACKFILL, [CheckResult("row_count", Status.FAILED)], NOW
    )
    record_checks(
        warehouse, "run_one", Operation.RECONCILE, [CheckResult("row_count", Status.PASSED)], NOW
    )

    rows = warehouse.query("select * from baw_ops.ingestion_reconciliation order by operation")
    assert [(row["operation"], row["status"]) for row in rows] == [
        ("backfill", "failed"),
        ("reconcile", "passed"),
    ]


def test_every_check_result_is_kept() -> None:
    warehouse = DuckDBWarehouse()
    create_ops_tables(warehouse)

    results = [
        CheckResult("row_count", Status.PASSED),
        CheckResult("game_types", Status.WARNED, "1 new types: X"),
    ]
    record_checks(warehouse, "run_one", Operation.BACKFILL, results, NOW)

    rows = warehouse.query("select * from baw_ops.ingestion_reconciliation order by check_name")
    assert [(row["check_name"], row["status"], row["detail"]) for row in rows] == [
        ("game_types", "warned", "1 new types: X"),
        ("row_count", "passed", ""),
    ]
