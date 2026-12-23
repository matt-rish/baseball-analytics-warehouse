import pytest

from baw.load import ENTITY_SCHEMAS
from baw.ops import RECONCILIATION_SCHEMA, RUNS_SCHEMA
from baw.warehouse import bigquery_schema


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
