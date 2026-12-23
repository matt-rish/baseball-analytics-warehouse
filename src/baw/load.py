"""Load one run's extracted files into tables of their own."""

from __future__ import annotations

from datetime import timedelta

from baw.config import Dataset
from baw.contracts import STATCAST_SCHEMA
from baw.manifest import Manifest
from baw.references import GAME_SCHEMA, PLAYER_SCHEMA, TEAM_SCHEMA, VENUE_SCHEMA
from baw.store import ObjectStore
from baw.warehouse import Warehouse

ENTITY_SCHEMAS = {
    "statcast": STATCAST_SCHEMA,
    "games": GAME_SCHEMA,
    "teams": TEAM_SCHEMA,
    "players": PLAYER_SCHEMA,
    "venues": VENUE_SCHEMA,
}

LOAD_TABLE_LIFETIME = timedelta(days=7)


def load_table(run_id: str, entity: str) -> str:
    return f"{Dataset.RAW}._load_{run_id}_{entity}"


def load_run(manifest: Manifest, store: ObjectStore, warehouse: Warehouse) -> None:
    """Fill one new table per entity. The published raw tables are not touched."""
    for entity, schema in ENTITY_SCHEMAS.items():
        table = load_table(manifest.run_id, entity)
        warehouse.drop_table(table)
        warehouse.create_table(table, schema, lifetime=LOAD_TABLE_LIFETIME)
        uris = [store.uri(item.path) for item in manifest.objects if item.entity == entity]
        if uris:
            warehouse.load(table, uris)
