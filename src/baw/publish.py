"""Move a reconciled run into the published raw tables."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from functools import partial

import pyarrow as pa

from baw.config import Dataset
from baw.load import ENTITY_SCHEMAS, StagedRun
from baw.reconcile import KEYS
from baw.store import ObjectStore
from baw.warehouse import Warehouse, literal, run_together

Key = tuple[int, ...]

RUN_COLUMNS = (
    pa.field("_run_id", pa.string()),
    pa.field("_extracted_at", pa.timestamp("us", tz="UTC")),
    pa.field("_loaded_at", pa.timestamp("us", tz="UTC")),
    pa.field("_source_object", pa.string()),
)
"""Where each published row came from."""


class PublishError(RuntimeError):
    """Raised when publishing would lose data."""


@dataclass(frozen=True, slots=True)
class Changes:
    """What a run would change. Dates and rows that already match are left alone."""

    dates: tuple[date, ...]
    references: Mapping[str, tuple[Key, ...]]
    """The keys to replace in each reference table that has any."""

    def __bool__(self) -> bool:
        return bool(self.dates or self.references)


def raw_table(entity: str) -> str:
    return f"{Dataset.RAW}.{entity}"


def create_raw_tables(warehouse: Warehouse) -> None:
    for entity, schema in ENTITY_SCHEMAS.items():
        columns = pa.schema([*schema, *RUN_COLUMNS])
        if entity == "statcast":
            warehouse.create_table(
                raw_table(entity), columns, partition_by="game_date", cluster_by=("game_pk",)
            )
        else:
            warehouse.create_table(raw_table(entity), columns)


def find_changes(staged: StagedRun, warehouse: Warehouse) -> Changes:
    """Compare a loaded run with the published tables, column by column.

    Data published from a later extraction is newer, so it is never replaced. A later run that
    found nothing to change leaves no mark on the data, so replaying a run that failed before it
    can still bring back what that failed run had extracted. In the same way, replaying a run brings
    back a game that a later run found missing from the schedule and removed.
    """
    _require_no_lost_dates(staged, warehouse)
    references = [entity for entity in ENTITY_SCHEMAS if entity != "statcast"]
    dates, *rows_by_entity = run_together(
        [
            partial(warehouse.query, _changed("statcast", ("game_date",), staged)),
            *(
                partial(warehouse.query, _changed(entity, KEYS[entity], staged))
                for entity in references
            ),
        ]
    )
    return Changes(
        dates=tuple(row["game_date"] for row in dates),
        references={
            entity: tuple(tuple(row.values()) for row in rows)
            for entity, rows in zip(references, rows_by_entity, strict=True)
            if rows
        },
    )


def publish_statements(
    staged: StagedRun, changes: Changes, store: ObjectStore, loaded_at: datetime
) -> list[str]:
    """Statements that replace the changed dates and rows. Run them in one transaction."""
    manifest = staged.manifest
    extracted_at = literal(manifest.created_at)
    folder = f"runs/{manifest.run_id}"
    statements = []
    if changes.dates:
        chosen = f"game_date in ({', '.join(literal(day) for day in changes.dates)})"
        prefix = literal(store.uri(f"{folder}/statcast/game_date="))
        source = f"concat({prefix}, cast(game_date as string), '/data.parquet')"
        statements += [
            # Another command may have published since the comparison.
            f"select case when exists (select 1 from {raw_table('statcast')} where {chosen} "
            f"and _extracted_at > {extracted_at}) "
            "then error('data from a later extraction was published meanwhile') end",
            f"delete from {raw_table('statcast')} where {chosen}",
            _insert("statcast", staged, loaded_at, source, chosen),
        ]
    for entity, keys in changes.references.items():
        source = literal(store.uri(f"{folder}/{entity}/data.parquet"))
        published = raw_table(entity)
        statements += [
            f"delete from {published} as r "
            f"where r._extracted_at <= {extracted_at} and {_has_key(entity, 'r', keys)}",
            # A row from a later extraction is still there, and stays.
            _insert(
                entity,
                staged,
                loaded_at,
                source,
                f"{_has_key(entity, 'n', keys)} and not exists "
                f"(select 1 from {published} as r where {_same_key(entity)})",
            ),
        ]
    return statements


def _insert(entity: str, staged: StagedRun, loaded_at: datetime, source: str, where: str) -> str:
    manifest = staged.manifest
    columns = ", ".join(ENTITY_SCHEMAS[entity].names)
    run_columns = ", ".join(column.name for column in RUN_COLUMNS)
    run_values = ", ".join(
        [literal(manifest.run_id), literal(manifest.created_at), literal(loaded_at), source]
    )
    return (
        f"insert into {raw_table(entity)} ({columns}, {run_columns}) "
        f"select {columns}, {run_values} from {staged.tables[entity]} as n where {where}"
    )


def _changed(entity: str, wanted: Sequence[str], staged: StagedRun) -> str:
    """SQL for the dates or keys whose rows differ, in either direction.

    Rows are compared with how often they occur, so repeated rows count as a difference.
    """
    loaded, published = staged.tables[entity], raw_table(entity)
    extracted_at = literal(staged.manifest.created_at)
    if entity == "statcast":
        # Naming the range lets BigQuery read only those partitions.
        in_range = f"r.game_date between {_range(staged)}"
        superseded = f"{in_range} and r.game_date = n.game_date"
        comparable = in_range
    else:
        superseded = _same_key(entity)
        comparable = f"exists (select 1 from {loaded} as n where {_same_key(entity)})"
    if entity == "games":
        # Also find games that the schedule no longer lists for these dates.
        comparable = f"(r.official_date between {_range(staged)} or {comparable})"
    counted = f"select {', '.join(ENTITY_SCHEMAS[entity].names)}, count(*) as copies"
    new_rows = (
        f"{counted} from {loaded} as n where not exists (select 1 from {published} as r "
        f"where {superseded} and r._extracted_at > {extracted_at}) group by all"
    )
    old_rows = (
        f"{counted} from {published} as r "
        f"where r._extracted_at <= {extracted_at} and {comparable} group by all"
    )
    names = ", ".join(wanted)
    return (
        f"select distinct {names} from ("
        f"(({new_rows}) except distinct ({old_rows})) "
        f"union all (({old_rows}) except distinct ({new_rows}))"
        f") as differences order by {names}"
    )


def _range(staged: StagedRun) -> str:
    return f"{literal(staged.manifest.start_date)} and {literal(staged.manifest.end_date)}"


def _same_key(entity: str) -> str:
    return " and ".join(f"n.{column} = r.{column}" for column in KEYS[entity])


def _has_key(entity: str, alias: str, keys: Sequence[Key]) -> str:
    columns = [f"{alias}.{column}" for column in KEYS[entity]]
    if len(columns) == 1:
        return f"{columns[0]} in ({', '.join(literal(key) for (key,) in keys)})"
    matches = (
        " and ".join(
            f"{column} = {literal(value)}" for column, value in zip(columns, key, strict=True)
        )
        for key in keys
    )
    return f"({' or '.join(f'({match})' for match in matches)})"


def _require_no_lost_dates(staged: StagedRun, warehouse: Warehouse) -> None:
    """A date that was published before should not vanish because a source left it out."""
    rows = warehouse.query(f"""
        select distinct r.game_date
        from {raw_table("statcast")} as r
        where r.game_date between {_range(staged)}
            and r._extracted_at <= {literal(staged.manifest.created_at)}
            and r.game_date not in (select game_date from {staged.tables["statcast"]})
        order by r.game_date
    """)
    if rows:
        missing = ", ".join(str(row["game_date"]) for row in rows)
        raise PublishError(f"this run has no pitches for dates already published: {missing}")
