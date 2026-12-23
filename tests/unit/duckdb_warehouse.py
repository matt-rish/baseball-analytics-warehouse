"""A warehouse in memory, so the pipeline's SQL runs for real without BigQuery."""

from collections.abc import Sequence
from datetime import timedelta
from typing import Any

import duckdb
import pyarrow as pa

from baw.config import Dataset

TYPES = {pa.string(): "VARCHAR", pa.int64(): "BIGINT", pa.float64(): "DOUBLE", pa.date32(): "DATE"}


class DuckDBWarehouse:
    def __init__(self) -> None:
        self.connection = duckdb.connect()
        self.connection.execute("set timezone = 'UTC'")
        self.lifetimes: dict[str, timedelta | None] = {}
        self.queries: list[str] = []
        for dataset in Dataset:
            self.connection.execute(f"create schema {dataset}")

    def create_table(
        self, table: str, schema: pa.Schema, *, lifetime: timedelta | None = None
    ) -> None:
        columns = ", ".join(
            f"{field.name} {TYPES.get(field.type, 'TIMESTAMPTZ')}" for field in schema
        )
        self.connection.execute(f"create table if not exists {table} ({columns})")
        self.lifetimes[table] = lifetime

    def drop_table(self, table: str) -> None:
        self.connection.execute(f"drop table if exists {table}")

    def load(self, table: str, uris: Sequence[str]) -> None:
        if self.connection.table(table).limit(1).fetchall():
            raise ValueError(f"{table} is not empty")
        target = dict(self._columns(f"from {table}"))
        source = dict(self._columns("from read_parquet($uris, union_by_name = true)", uris))
        wrong = [name for name in target.keys() & source.keys() if target[name] != source[name]]
        if wrong:
            raise TypeError(f"{table} has other types for: {', '.join(sorted(wrong))}")
        columns = ", ".join(target)
        self.connection.execute(
            f"insert into {table} select {columns} "
            "from read_parquet($uris, union_by_name = true, hive_partitioning = false)",
            {"uris": list(uris)},
        )

    def _columns(self, source: str, uris: Sequence[str] | None = None) -> list[tuple[str, str]]:
        parameters = {"uris": list(uris)} if uris else None
        described = self.connection.execute(f"describe select * {source}", parameters)
        return [(name, type_) for name, type_, *_ in described.fetchall()]

    def append(self, table: str, rows: pa.Table) -> None:
        self.connection.register("new_rows", rows)
        self.connection.execute(f"insert into {table} select * from new_rows")
        self.connection.unregister("new_rows")

    def query(self, sql: str) -> list[dict[str, Any]]:
        self.queries.append(sql)
        result = self.connection.execute(sql)
        names = [column[0] for column in result.description or []]
        return [dict(zip(names, row, strict=True)) for row in result.fetchall()]
