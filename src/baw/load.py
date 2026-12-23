"""Load one run's extracted files into tables of their own."""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass
from datetime import timedelta
from functools import partial
from uuid import uuid4

from baw.config import Dataset
from baw.contracts import STATCAST_SCHEMA
from baw.manifest import Manifest
from baw.references import GAME_SCHEMA, PLAYER_SCHEMA, TEAM_SCHEMA, VENUE_SCHEMA
from baw.store import ObjectStore
from baw.warehouse import Warehouse, run_together

ENTITY_SCHEMAS = {
    "statcast": STATCAST_SCHEMA,
    "games": GAME_SCHEMA,
    "teams": TEAM_SCHEMA,
    "players": PLAYER_SCHEMA,
    "venues": VENUE_SCHEMA,
}

LOAD_TABLE_LIFETIME = timedelta(days=7)


@dataclass(frozen=True, slots=True)
class StagedRun:
    """A run, and the tables that one command loads it into.

    Every command gets new tables, so two commands on the same run cannot disturb each other.
    """

    manifest: Manifest
    tables: Mapping[str, str]

    @classmethod
    def of(cls, manifest: Manifest) -> StagedRun:
        prefix = f"{Dataset.RAW}._load_{manifest.run_id}_{uuid4().hex[:8]}"
        return cls(manifest, {entity: f"{prefix}_{entity}" for entity in ENTITY_SCHEMAS})


def load_run(staged: StagedRun, store: ObjectStore, warehouse: Warehouse) -> None:
    """Fill one new table per entity. The published raw tables are not touched."""
    run_together(
        [partial(_load_entity, entity, staged, store, warehouse) for entity in staged.tables]
    )


def drop_load_tables(staged: StagedRun, warehouse: Warehouse) -> None:
    # A table that cannot be dropped expires by itself, so this never hides a run's outcome.
    with suppress(Exception):
        run_together([partial(warehouse.drop_table, table) for table in staged.tables.values()])


def _load_entity(entity: str, staged: StagedRun, store: ObjectStore, warehouse: Warehouse) -> None:
    table = staged.tables[entity]
    warehouse.create_table(table, ENTITY_SCHEMAS[entity], lifetime=LOAD_TABLE_LIFETIME)
    uris = [store.uri(item.path) for item in staged.manifest.objects if item.entity == entity]
    if uris:
        warehouse.load(table, uris)
