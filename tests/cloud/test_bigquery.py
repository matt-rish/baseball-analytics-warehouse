"""Checks the BigQuery and Cloud Storage adapters against the dev project.

Not part of the default test run. After `scripts/cloud/bootstrap.sh dev`:

    uv run --env-file .env pytest tests/cloud
"""

import os
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pyarrow as pa
import pytest
import requests
from fakes import GAME_PK, FakeWeb, add_column, complete_game_csv, game, one_game, response
from google.api_core.exceptions import GoogleAPICallError
from google.cloud import bigquery, storage

from baw.config import LOCATION, Dataset, Settings, Target
from baw.extract import extract
from baw.load import ENTITY_SCHEMAS, load_run, load_table
from baw.manifest import Manifest
from baw.ops import RUNS_SCHEMA
from baw.reconcile import Status, reconcile
from baw.sources import SAVANT_CSV_URL, MlbStats, Savant
from baw.store import GcsStore, ObjectExistsError
from baw.warehouse import BigQueryWarehouse

DAY = date(2026, 4, 1)
SETTINGS = Settings.from_env(os.environ, Target.DEV)


NEXT_DAY = date(2026, 4, 2)


def two_games(url: str, params: dict[str, Any]) -> requests.Response:
    """One game a day. Only the second day has a column the schema does not know."""
    if url.endswith("/schedule"):
        games = [game(GAME_PK), game(GAME_PK + 1, official_date=NEXT_DAY.isoformat())]
        return response({"dates": [{"games": games}]})
    if url == SAVANT_CSV_URL and params["game_date_gt"] == NEXT_DAY.isoformat():
        return response(add_column(complete_game_csv(GAME_PK + 1, NEXT_DAY.isoformat())))
    return one_game(url, params)


@pytest.fixture(scope="module")
def client() -> bigquery.Client:
    return bigquery.Client(project=SETTINGS.gcp_project, location=LOCATION)


@pytest.fixture(scope="module")
def store() -> GcsStore:
    return GcsStore(storage.Client(project=SETTINGS.gcp_project).bucket(SETTINGS.gcs_bucket))


@pytest.fixture(scope="module")
def manifest(client: bigquery.Client, store: GcsStore) -> Iterator[Manifest]:
    """A small run under its own test name, removed afterwards."""
    now = datetime.now(UTC)
    run_id = f"test_{now:%Y%m%dt%H%M%S%f}"
    http = FakeWeb(two_games).client()
    try:
        yield extract(
            DAY,
            NEXT_DAY,
            run_id=run_id,
            created_at=now,
            savant=Savant(http),
            mlb=MlbStats(http),
            store=store,
        )
    finally:
        for entity in ENTITY_SCHEMAS:
            table = f"{SETTINGS.gcp_project}.{load_table(run_id, entity)}"
            client.delete_table(table, not_found_ok=True)
        bucket = storage.Client(project=SETTINGS.gcp_project).bucket(SETTINGS.gcs_bucket)
        for blob in bucket.list_blobs(prefix=f"runs/{run_id}/"):
            blob.delete()


def test_run_loads_and_reconciles(
    client: bigquery.Client, store: GcsStore, manifest: Manifest
) -> None:
    warehouse = BigQueryWarehouse(client)

    # The second load replaces the first, as a replay does.
    load_run(manifest, store, warehouse)
    load_run(manifest, store, warehouse)
    results = reconcile(manifest, store, warehouse)

    problems = {result.name: result for result in results if result.status is not Status.PASSED}
    assert set(problems) == {"source_schema"}, problems
    table = client.get_table(f"{SETTINGS.gcp_project}.{load_table(manifest.run_id, 'statcast')}")
    assert [field.name for field in table.schema] == ENTITY_SCHEMAS["statcast"].names
    assert table.expires is not None


def test_history_rows_are_added_and_read_back(client: bigquery.Client) -> None:
    warehouse = BigQueryWarehouse(client)
    now = datetime.now(UTC)
    table = f"{Dataset.OPS}._test_{now:%Y%m%dt%H%M%S%f}"
    row = dict.fromkeys(RUNS_SCHEMA.names) | {
        "run_id": "test",
        "start_date": DAY,
        "pitches": 8,
        "recorded_at": now,
    }
    rows = pa.Table.from_pylist([row], schema=RUNS_SCHEMA)
    try:
        for _ in range(2):
            warehouse.create_table(table, RUNS_SCHEMA, lifetime=timedelta(hours=1))
            warehouse.append(table, rows)

        assert warehouse.query(f"select * from {table}") == [row, row]
    finally:
        warehouse.drop_table(table)


def test_wrong_column_type_cannot_be_loaded(
    client: bigquery.Client, store: GcsStore, manifest: Manifest
) -> None:
    warehouse = BigQueryWarehouse(client)
    table = f"{Dataset.RAW}._test_{manifest.run_id}"
    [venues] = [item for item in manifest.objects if item.entity == "venues"]
    schema = pa.schema([pa.field("venue_id", pa.string())])
    try:
        warehouse.create_table(table, schema, lifetime=timedelta(hours=1))

        with pytest.raises(GoogleAPICallError, match="venue_id"):
            warehouse.load(table, [store.uri(venues.path)])
    finally:
        warehouse.drop_table(table)


def test_stored_objects_cannot_be_overwritten(store: GcsStore, manifest: Manifest) -> None:
    path = Manifest.path_for(manifest.run_id)

    with pytest.raises(ObjectExistsError):
        store.write(path, b"changed")

    assert Manifest.from_json(store.read(path).decode()) == manifest
