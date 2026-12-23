"""The record of what one run extracted."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import date, datetime
from typing import Any

VERSION = 1


@dataclass(frozen=True, slots=True)
class ExtractedObject:
    entity: str
    path: str
    rows: int
    sha256: str
    schema_fingerprint: str


@dataclass(frozen=True, slots=True)
class Manifest:
    run_id: str
    start_date: date
    end_date: date
    created_at: datetime
    objects: tuple[ExtractedObject, ...]
    warnings: tuple[str, ...]
    at_bats_without_pitches: tuple[tuple[int, int], ...] = ()
    """Game and at-bat numbers that Savant leaves out because they ended before a pitch."""

    @staticmethod
    def path_for(run_id: str) -> str:
        return f"runs/{run_id}/manifest.json"

    def rows(self, entity: str) -> int:
        return sum(item.rows for item in self.objects if item.entity == entity)

    def to_json(self) -> str:
        return json.dumps({"version": VERSION, **asdict(self)}, default=_isoformat, indent=2)

    @classmethod
    def from_json(cls, text: str) -> Manifest:
        content: dict[str, Any] = json.loads(text)
        if content["version"] != VERSION:
            raise ValueError(f"unsupported manifest version: {content['version']}")
        return cls(
            run_id=content["run_id"],
            start_date=date.fromisoformat(content["start_date"]),
            end_date=date.fromisoformat(content["end_date"]),
            created_at=datetime.fromisoformat(content["created_at"]),
            objects=tuple(ExtractedObject(**item) for item in content["objects"]),
            warnings=tuple(content["warnings"]),
            # Runs from before this was recorded do not have it.
            at_bats_without_pitches=tuple(
                (game_pk, at_bat) for game_pk, at_bat in content.get("at_bats_without_pitches", ())
            ),
        )


def _isoformat(value: date | datetime) -> str:
    return value.isoformat()
