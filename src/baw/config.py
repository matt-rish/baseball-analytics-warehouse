"""Locked project values and the settings that vary by environment."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

SEASONS = (2021, 2022, 2023, 2024, 2025, 2026)
SNAPSHOT_THROUGH_DATE = date(2026, 10, 28)
LOCATION = "US"


class Dataset(StrEnum):
    RAW = "baw_raw"
    STAGING = "baw_staging"
    INTERMEDIATE = "baw_intermediate"
    ANALYTICS = "baw_analytics"
    OPS = "baw_ops"


class Target(StrEnum):
    DEV = "dev"
    PROD = "prod"


class ConfigError(ValueError):
    """Raised when the environment does not describe a usable target."""


@dataclass(frozen=True, slots=True)
class Settings:
    target: Target
    gcp_project: str

    @property
    def gcs_bucket(self) -> str:
        return f"baw-{self.gcp_project}"

    @classmethod
    def from_env(cls, env: Mapping[str, str], target: Target) -> Settings:
        variable = f"GCP_PROJECT_{target.name}"
        project = env.get(variable, "").strip()
        if not project:
            raise ConfigError(f"{variable} is not set. Copy .env.example to .env and fill it in.")
        return cls(target=target, gcp_project=project)
