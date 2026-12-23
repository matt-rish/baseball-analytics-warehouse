"""Run the pipeline from extraction to publication, and keep a record of every outcome."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta

from baw.config import SEASONS, SNAPSHOT_THROUGH_DATE
from baw.extract import extract, new_run_id
from baw.load import StagedRun, drop_load_tables, load_run
from baw.manifest import Manifest
from baw.ops import (
    RUNS_TABLE,
    Operation,
    RunRecord,
    RunStatus,
    create_ops_tables,
    insert_run,
    record_checks,
    record_run,
)
from baw.publish import (
    PublishError,
    create_raw_tables,
    find_changes,
    publish_statements,
    raw_table,
)
from baw.reconcile import CheckResult, ReconciliationError, reconcile, require_publishable
from baw.sources import MlbStats, Savant
from baw.store import ObjectStore
from baw.warehouse import Warehouse, literal

SNAPSHOT_START_DATE = date(SEASONS[0], 1, 1)


class RunError(RuntimeError):
    """Raised when a run fails, after its outcome is recorded if that is possible."""


class UnclearOutcomeError(RunError):
    """Raised when a commit failed and history could not be read to see whether it went through."""


@dataclass(frozen=True, slots=True)
class Skipped:
    """A range that was accepted before."""

    start_date: date
    end_date: date


@dataclass(frozen=True, slots=True)
class Freshness:
    through_date: date | None
    pitches: int

    @property
    def is_complete(self) -> bool:
        return self.through_date is not None and self.through_date >= SNAPSHOT_THROUGH_DATE


@dataclass(frozen=True, slots=True)
class Pipeline:
    store: ObjectStore
    warehouse: Warehouse
    savant: Savant
    mlb: MlbStats
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))

    def prepare(self) -> None:
        """Create the permanent tables if they do not exist."""
        create_raw_tables(self.warehouse)
        create_ops_tables(self.warehouse)

    def backfill(
        self, start: date, end: date, *, again: bool = False
    ) -> Iterator[RunRecord | Skipped]:
        """Extract and publish one calendar month at a time.

        Ranges that were accepted before are skipped unless `again` is set, so a backfill that
        stopped can be started again with the same dates.
        """
        if start < SNAPSHOT_START_DATE or end > SNAPSHOT_THROUGH_DATE:
            raise ValueError(
                f"the snapshot covers {SNAPSHOT_START_DATE} to {SNAPSHOT_THROUGH_DATE}"
            )
        self.prepare()
        for first, last in months(start, end):
            if not again and self._is_accepted(first, last):
                yield Skipped(first, last)
            else:
                yield self._extract_and_publish(first, last)

    def replay(self, run_id: str) -> RunRecord:
        """Publish a stored run again without asking the sources for anything."""
        self.prepare()
        return self._load_and_publish(self._manifest(run_id), Operation.REPLAY)

    def reconcile(self, run_id: str) -> list[CheckResult]:
        """Load a stored run and check it, without publishing."""
        self.prepare()
        staged = StagedRun.of(self._manifest(run_id))
        try:
            return self._load_and_check(staged, Operation.RECONCILE, self.clock())
        finally:
            drop_load_tables(staged, self.warehouse)

    def freshness(self) -> Freshness:
        self.prepare()
        [row] = self.warehouse.query(
            f"select max(game_date) as through_date, count(*) as pitches "
            f"from {raw_table('statcast')}"
        )
        return Freshness(row["through_date"], row["pitches"])

    def _extract_and_publish(self, start: date, end: date) -> RunRecord:
        now = self.clock()
        run_id = new_run_id(start, end, now)
        try:
            manifest = extract(
                start,
                end,
                run_id=run_id,
                created_at=now,
                savant=self.savant,
                mlb=self.mlb,
                store=self.store,
            )
        except Exception as error:
            failed = RunRecord(
                run_id=run_id,
                operation=Operation.BACKFILL,
                status=RunStatus.FAILED,
                start_date=start,
                end_date=end,
                manifest_uri=None,
                pitches=None,
                dates_changed=0,
                detail=str(error),
                recorded_at=self.clock(),
            )
            raise self._run_error("was not extracted", failed) from error
        return self._load_and_publish(manifest, Operation.BACKFILL)

    def _load_and_publish(self, manifest: Manifest, operation: Operation) -> RunRecord:
        staged = StagedRun.of(manifest)
        unchanged = RunRecord(
            run_id=manifest.run_id,
            operation=operation,
            status=RunStatus.UNCHANGED,
            start_date=manifest.start_date,
            end_date=manifest.end_date,
            manifest_uri=self.store.uri(Manifest.path_for(manifest.run_id)),
            pitches=manifest.rows("statcast"),
            dates_changed=0,
            detail="",
            recorded_at=self.clock(),
        )
        try:
            require_publishable(self._load_and_check(staged, operation, unchanged.recorded_at))
            changes = find_changes(staged, self.warehouse)
            if not changes:
                record_run(self.warehouse, unchanged)
                return unchanged
            replaced = [f"{len(keys)} {entity}" for entity, keys in changes.references.items()]
            published = replace(
                unchanged,
                status=RunStatus.PUBLISHED,
                dates_changed=len(changes.dates),
                detail=f"references updated: {', '.join(replaced)}" if replaced else "",
            )
            self._commit(
                publish_statements(staged, changes, self.store, published.recorded_at), published
            )
            return published
        except UnclearOutcomeError:
            raise
        except Exception as error:
            rejected = isinstance(error, (ReconciliationError, PublishError))
            status = RunStatus.REJECTED if rejected else RunStatus.FAILED
            failed = replace(unchanged, status=status, detail=str(error))
            raise self._run_error("was not published", failed) from error
        finally:
            drop_load_tables(staged, self.warehouse)

    def _commit(self, statements: list[str], record: RunRecord) -> None:
        """Publish data together with its history row, so neither exists without the other."""
        try:
            self.warehouse.run_in_transaction([*statements, insert_run(record)])
        except Exception as error:
            # The reply can be lost after the commit went through. The history row tells.
            try:
                recorded = self._is_recorded(record)
            except Exception as lookup_error:
                raise UnclearOutcomeError(
                    f"{record.run_id} may have been published, so replay it to be sure: {error}"
                ) from lookup_error
            if not recorded:
                raise

    def _load_and_check(
        self, staged: StagedRun, operation: Operation, now: datetime
    ) -> list[CheckResult]:
        load_run(staged, self.store, self.warehouse)
        results = reconcile(staged, self.store, self.warehouse)
        record_checks(self.warehouse, staged.manifest.run_id, operation, results, now)
        return results

    def _run_error(self, what: str, failed: RunRecord) -> RunError:
        message = f"{failed.run_id} {what}: {failed.detail}"
        try:
            record_run(self.warehouse, failed)
        except Exception as error:
            message += f" (this outcome could not be recorded: {error})"
        return RunError(message)

    def _manifest(self, run_id: str) -> Manifest:
        return Manifest.from_json(self.store.read(Manifest.path_for(run_id)).decode())

    def _is_recorded(self, record: RunRecord) -> bool:
        [row] = self.warehouse.query(f"""
            select count(*) as n
            from {RUNS_TABLE}
            where run_id = {literal(record.run_id)}
                and operation = {literal(record.operation)}
                and recorded_at = {literal(record.recorded_at)}
        """)
        return bool(row["n"])

    def _is_accepted(self, start: date, end: date) -> bool:
        accepted = ", ".join(
            literal(status) for status in (RunStatus.PUBLISHED, RunStatus.UNCHANGED)
        )
        [row] = self.warehouse.query(f"""
            select count(*) as n
            from {RUNS_TABLE}
            where start_date <= {literal(start)}
                and end_date >= {literal(end)}
                and status in ({accepted})
        """)
        return bool(row["n"])


def months(start: date, end: date) -> Iterator[tuple[date, date]]:
    """Split a range at the ends of calendar months."""
    if start > end:
        raise ValueError(f"start {start} is after end {end}")
    while start <= end:
        next_month = (start.replace(day=1) + timedelta(days=32)).replace(day=1)
        last = min(end, next_month - timedelta(days=1))
        yield start, last
        start = last + timedelta(days=1)
