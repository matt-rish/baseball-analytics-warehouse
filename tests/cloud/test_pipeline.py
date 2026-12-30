"""Runs the whole pipeline on BigQuery, on tables of its own instead of the published ones."""

import os
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
import requests
from fakes import GAME_PK, FakeWeb, complete_game_csv, game, one_game, response
from google.api_core.exceptions import GoogleAPICallError
from google.cloud import bigquery, storage

from baw import publish
from baw.config import LOCATION, Dataset, Settings, Target
from baw.load import ENTITY_SCHEMAS
from baw.ops import RunStatus
from baw.service import Pipeline, RunError
from baw.sources import SAVANT_CSV_URL, MlbStats, Savant
from baw.store import GcsStore
from baw.warehouse import BigQueryWarehouse

SETTINGS = Settings.from_env(os.environ, Target.DEV)
FIRST, SECOND = date(2026, 4, 1), date(2026, 4, 2)


def two_days(url: str, params: dict[str, Any]) -> requests.Response:
    if url.endswith("/schedule"):
        games = [game(GAME_PK), game(GAME_PK + 1, official_date=str(SECOND))]
        return response({"dates": [{"games": games}]})
    if url == SAVANT_CSV_URL and params["game_date_gt"] == str(SECOND):
        return response(complete_game_csv(GAME_PK + 1, str(SECOND)))
    return one_game(url, params)


class RecordingStore(GcsStore):
    """Remembers what it wrote, so a test removes its own files and no others."""

    def __init__(self, bucket: storage.Bucket) -> None:
        super().__init__(bucket)
        self.written: list[str] = []

    def write(self, path: str, data: bytes) -> None:
        super().write(path, data)
        self.written.append(path)


@pytest.fixture
def pipeline(monkeypatch: pytest.MonkeyPatch) -> Iterator[Pipeline]:
    token = uuid4().hex[:8]
    tables = {entity: f"{Dataset.RAW}._test_{token}_{entity}" for entity in ENTITY_SCHEMAS}
    runs, checks = (f"{Dataset.OPS}._test_{token}_{name}" for name in ("runs", "checks"))
    for module in ("baw.publish", "baw.service"):
        monkeypatch.setattr(f"{module}.raw_table", tables.__getitem__)
    for module in ("baw.ops", "baw.service"):
        monkeypatch.setattr(f"{module}.RUNS_TABLE", runs)
    monkeypatch.setattr("baw.ops.RECONCILIATION_TABLE", checks)

    warehouse = BigQueryWarehouse(bigquery.Client(project=SETTINGS.gcp_project, location=LOCATION))
    bucket = storage.Client(project=SETTINGS.gcp_project).bucket(SETTINGS.gcs_bucket)
    store = RecordingStore(bucket)
    http = FakeWeb(two_days).client()
    # Each test has its own past time, so tests that run at once never share a run ID.
    offset = timedelta(minutes=int(token, 16) % 1_000_000)
    try:
        yield Pipeline(
            store, warehouse, Savant(http), MlbStats(http), lambda: datetime.now(UTC) - offset
        )
    finally:
        for table in (*tables.values(), runs, checks):
            warehouse.drop_table(table)
        for path in store.written:
            bucket.blob(path).delete()


def state(pipeline: Pipeline) -> list[tuple[Any, ...]]:
    rows = pipeline.warehouse.query(
        "select game_date, count(*) as pitches, min(description) as description "
        f"from {publish.raw_table('statcast')} group by game_date order by game_date"
    )
    return [tuple(row.values()) for row in rows]


def test_replay_repairs_only_what_changed(pipeline: Pipeline) -> None:
    [record] = pipeline.backfill(FIRST, SECOND)
    assert (record.status, record.pitches) == (RunStatus.PUBLISHED, 16)
    published = state(pipeline)
    assert [(day, pitches) for day, pitches, _ in published] == [(FIRST, 8), (SECOND, 8)]

    teams, players = publish.raw_table("teams"), publish.raw_table("players")
    pipeline.warehouse.run_in_transaction(
        [
            f"delete from {publish.raw_table('statcast')} "
            f"where game_date = '{SECOND}' and pitch_number = 1",
            f"insert into {teams} select * from {teams}",
            f"delete from {players} where player_id = 668964",
        ]
    )
    repaired = pipeline.replay(record.run_id)

    assert (repaired.status, repaired.dates_changed) == (RunStatus.PUBLISHED, 1)
    assert repaired.detail == "references updated: 2 teams, 1 players"
    assert state(pipeline) == published


def test_matching_run_and_failed_transaction_change_nothing(pipeline: Pipeline) -> None:
    [record] = pipeline.backfill(FIRST, SECOND)
    published = state(pipeline)

    assert pipeline.replay(record.run_id).status is RunStatus.UNCHANGED
    with pytest.raises(GoogleAPICallError, match="missing_table"):
        pipeline.warehouse.run_in_transaction(
            [
                f"delete from {publish.raw_table('statcast')} where true",
                "insert into baw_raw.missing_table values (1)",
            ]
        )

    assert state(pipeline) == published


def test_data_from_a_later_extraction_is_kept(
    pipeline: Pipeline, monkeypatch: pytest.MonkeyPatch
) -> None:
    [record] = pipeline.backfill(FIRST, SECOND)
    pitches = publish.raw_table("statcast")
    pipeline.warehouse.run_in_transaction([f"delete from {pitches} where pitch_number = 1"])
    changed = state(pipeline)
    original = BigQueryWarehouse.run_in_transaction

    def after_a_newer_run(self: BigQueryWarehouse, statements: list[str]) -> None:
        original(self, [f"update {pitches} set _extracted_at = '2100-01-01' where true"])
        original(self, statements)

    monkeypatch.setattr(BigQueryWarehouse, "run_in_transaction", after_a_newer_run)

    with pytest.raises(RunError, match="later extraction"):
        pipeline.replay(record.run_id)

    assert state(pipeline) == changed
