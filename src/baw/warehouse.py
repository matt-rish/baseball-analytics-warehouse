"""The few operations the pipeline needs from BigQuery."""

from __future__ import annotations

import io
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from typing import Any, Protocol

import pyarrow as pa
import pyarrow.parquet as pq
from google.cloud import bigquery

from baw.config import LOCATION

MAXIMUM_BYTES_BILLED = 100 * 1024**3
CONCURRENT_CALLS = 8


class Warehouse(Protocol):
    """Tables are named `dataset.table`."""

    def create_table(
        self,
        table: str,
        schema: pa.Schema,
        *,
        lifetime: timedelta | None = None,
        partition_by: str | None = None,
        cluster_by: Sequence[str] = (),
    ) -> None:
        """Create a table unless it exists."""

    def drop_table(self, table: str) -> None:
        """Drop a table if it exists."""

    def load(self, table: str, uris: Sequence[str]) -> None:
        """Fill an empty table from Parquet files, leaving out columns it does not have."""

    def append(self, table: str, rows: pa.Table) -> None: ...

    def query(self, sql: str) -> list[dict[str, Any]]: ...

    def run_in_transaction(self, statements: Sequence[str]) -> None:
        """Apply every statement, or none of them if one fails."""


class BigQueryWarehouse:
    def __init__(self, client: bigquery.Client) -> None:
        self._client = client

    @classmethod
    def for_project(cls, project: str) -> BigQueryWarehouse:
        return cls(bigquery.Client(project=project, location=LOCATION))

    def create_table(
        self,
        table: str,
        schema: pa.Schema,
        *,
        lifetime: timedelta | None = None,
        partition_by: str | None = None,
        cluster_by: Sequence[str] = (),
    ) -> None:
        definition = bigquery.Table(self._id(table), schema=bigquery_schema(schema))
        if lifetime:
            definition.expires = datetime.now(UTC) + lifetime
        if partition_by:
            definition.time_partitioning = bigquery.TimePartitioning(field=partition_by)
        if cluster_by:
            definition.clustering_fields = list(cluster_by)
        self._client.create_table(definition, exists_ok=True)

    def drop_table(self, table: str) -> None:
        self._client.delete_table(self._id(table), not_found_ok=True)

    def load(self, table: str, uris: Sequence[str]) -> None:
        config = bigquery.LoadJobConfig(
            source_format=bigquery.SourceFormat.PARQUET,
            write_disposition=bigquery.WriteDisposition.WRITE_EMPTY,
            ignore_unknown_values=True,
        )
        self._client.load_table_from_uri(list(uris), self._id(table), job_config=config).result()

    def append(self, table: str, rows: pa.Table) -> None:
        file = io.BytesIO()
        pq.write_table(rows, file)
        config = bigquery.LoadJobConfig(
            source_format=bigquery.SourceFormat.PARQUET,
            write_disposition=bigquery.WriteDisposition.WRITE_APPEND,
        )
        self._client.load_table_from_file(
            file, self._id(table), rewind=True, job_config=config
        ).result()

    def query(self, sql: str) -> list[dict[str, Any]]:
        config = bigquery.QueryJobConfig(maximum_bytes_billed=MAXIMUM_BYTES_BILLED)
        return [dict(row) for row in self._client.query_and_wait(sql, job_config=config)]

    def run_in_transaction(self, statements: Sequence[str]) -> None:
        # BigQuery undoes an open transaction when a script fails.
        script = ";\n".join(["begin transaction", *statements, "commit transaction"])
        config = bigquery.QueryJobConfig(maximum_bytes_billed=MAXIMUM_BYTES_BILLED)
        self._client.query_and_wait(script, job_config=config)

    def _id(self, table: str) -> str:
        return f"{self._client.project}.{table}"


def run_together[T](calls: Sequence[Callable[[], T]]) -> list[T]:
    """Make independent warehouse calls at the same time, and return their results in order.

    Every call finishes, even if another one fails.
    """
    with ThreadPoolExecutor(CONCURRENT_CALLS) as pool:
        running = [pool.submit(call) for call in calls]
    return [call.result() for call in running]


def literal(value: str | int | date | datetime | None) -> str:
    """Write a value as SQL that BigQuery and DuckDB both read the same way."""
    if value is None:
        return "null"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, datetime):
        return f"timestamp '{value.astimezone(UTC):%Y-%m-%d %H:%M:%S.%f}+00'"
    if isinstance(value, date):
        return f"date '{value}'"
    if "'" in value or "\\" in value or "\n" in value:
        raise ValueError(f"cannot quote {value!r}")
    return f"'{value}'"


def bigquery_schema(schema: pa.Schema) -> list[bigquery.SchemaField]:
    """Columns stay nullable, so a missing value is reported by a check, not a failed load."""
    return [bigquery.SchemaField(field.name, _bigquery_type(field.type)) for field in schema]


def _bigquery_type(type_: pa.DataType) -> str:
    if pa.types.is_timestamp(type_):
        return "TIMESTAMP"
    return {
        pa.string(): "STRING",
        pa.int64(): "INT64",
        pa.float64(): "FLOAT64",
        pa.date32(): "DATE",
    }[type_]
