"""The permanent record of runs and their checks."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import date, datetime
from enum import StrEnum

import pyarrow as pa

from baw.config import Dataset
from baw.reconcile import CheckResult
from baw.warehouse import Warehouse, literal

RUNS_TABLE = f"{Dataset.OPS}.ingestion_runs"
RECONCILIATION_TABLE = f"{Dataset.OPS}.ingestion_reconciliation"

RUNS_SCHEMA = pa.schema(
    [
        pa.field("run_id", pa.string()),
        pa.field("operation", pa.string()),
        pa.field("status", pa.string()),
        pa.field("start_date", pa.date32()),
        pa.field("end_date", pa.date32()),
        pa.field("manifest_uri", pa.string()),
        pa.field("pitches", pa.int64()),
        pa.field("dates_changed", pa.int64()),
        pa.field("detail", pa.string()),
        pa.field("recorded_at", pa.timestamp("us", tz="UTC")),
    ]
)

RECONCILIATION_SCHEMA = pa.schema(
    [
        pa.field("run_id", pa.string()),
        pa.field("operation", pa.string()),
        pa.field("check_name", pa.string()),
        pa.field("status", pa.string()),
        pa.field("detail", pa.string()),
        pa.field("checked_at", pa.timestamp("us", tz="UTC")),
    ]
)


class Operation(StrEnum):
    BACKFILL = "backfill"
    REPLAY = "replay"
    RECONCILE = "reconcile"


class RunStatus(StrEnum):
    PUBLISHED = "published"
    UNCHANGED = "unchanged"
    REJECTED = "rejected"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class RunRecord:
    """The outcome of one operation. Outcomes are added, never updated.

    The manifest and pitch count are empty when a run fails before it has them.
    """

    run_id: str
    operation: Operation
    status: RunStatus
    start_date: date
    end_date: date
    manifest_uri: str | None
    pitches: int | None
    dates_changed: int
    detail: str
    recorded_at: datetime


def create_ops_tables(warehouse: Warehouse) -> None:
    warehouse.create_table(RUNS_TABLE, RUNS_SCHEMA)
    warehouse.create_table(RECONCILIATION_TABLE, RECONCILIATION_SCHEMA)


def record_run(warehouse: Warehouse, record: RunRecord) -> None:
    warehouse.append(RUNS_TABLE, pa.Table.from_pylist([asdict(record)], schema=RUNS_SCHEMA))


def insert_run(record: RunRecord) -> str:
    """The same row as `record_run`, as a statement that can join a transaction."""
    row = asdict(record)
    values = ", ".join(literal(row[column]) for column in RUNS_SCHEMA.names)
    return f"insert into {RUNS_TABLE} ({', '.join(RUNS_SCHEMA.names)}) values ({values})"


def record_checks(
    warehouse: Warehouse,
    run_id: str,
    operation: Operation,
    results: Iterable[CheckResult],
    checked_at: datetime,
) -> None:
    """Add check results. Give them the `recorded_at` of their run record, so the two join."""
    rows = [
        {
            "run_id": run_id,
            "operation": operation,
            "check_name": result.name,
            "status": result.status,
            "detail": result.detail,
            "checked_at": checked_at,
        }
        for result in results
    ]
    warehouse.append(RECONCILIATION_TABLE, pa.Table.from_pylist(rows, schema=RECONCILIATION_SCHEMA))
