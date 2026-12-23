import threading
from datetime import date, datetime, timedelta, timezone
from functools import partial
from typing import Any
from unittest.mock import Mock

import pytest

from baw.load import ENTITY_SCHEMAS
from baw.ops import RECONCILIATION_SCHEMA, RUNS_SCHEMA
from baw.warehouse import BigQueryWarehouse, bigquery_schema, literal, run_together


@pytest.mark.parametrize("schema", [*ENTITY_SCHEMAS.values(), RUNS_SCHEMA, RECONCILIATION_SCHEMA])
def test_every_table_has_a_bigquery_schema(schema: object) -> None:
    fields = bigquery_schema(schema)

    assert [field.name for field in fields] == schema.names  # type: ignore[attr-defined]
    assert {field.mode for field in fields} == {"NULLABLE"}


def test_types_map_to_bigquery() -> None:
    types = {field.name: field.field_type for field in bigquery_schema(ENTITY_SCHEMAS["games"])}

    assert types["game_pk"] == "INT64"
    assert types["official_date"] == "DATE"
    assert types["start_time"] == "TIMESTAMP"
    assert types["game_type"] == "STRING"


@pytest.mark.parametrize(
    ("value", "sql"),
    [
        (None, "null"),
        (3, "3"),
        ("text", "'text'"),
        (date(2026, 4, 1), "date '2026-04-01'"),
        (
            datetime(2026, 4, 1, 12, 30, tzinfo=timezone(timedelta(hours=-5))),
            "timestamp '2026-04-01 17:30:00.000000+00'",
        ),
    ],
)
def test_literals(value: Any, sql: str) -> None:
    assert literal(value) == sql


@pytest.mark.parametrize("value", ["it's", "back\\slash", "two\nlines"])
def test_unsafe_text_is_never_written_into_sql(value: str) -> None:
    with pytest.raises(ValueError, match="cannot quote"):
        literal(value)


def test_calls_run_together_and_keep_their_order() -> None:
    all_started = threading.Barrier(3, timeout=5)

    def call(number: int) -> int:
        all_started.wait()
        return number

    assert run_together([partial(call, number) for number in range(3)]) == [0, 1, 2]


def test_a_failed_call_does_not_stop_the_others() -> None:
    finished = []

    def fail() -> None:
        raise ValueError("first")

    with pytest.raises(ValueError, match="first"):
        run_together([fail, lambda: finished.append("second")])

    assert finished == ["second"]


def test_bigquery_transaction_is_one_script() -> None:
    client = Mock(project="example")

    BigQueryWarehouse(client).run_in_transaction(["delete from a", "insert into a select 1"])

    [call] = client.query_and_wait.call_args_list
    assert call.args == (
        "begin transaction;\ndelete from a;\ninsert into a select 1;\ncommit transaction",
    )
