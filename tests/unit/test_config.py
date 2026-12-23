from datetime import date

import pytest

from baw.config import SEASONS, SNAPSHOT_THROUGH_DATE, ConfigError, Dataset, Settings, Target


def test_snapshot_scope_is_locked() -> None:
    assert SEASONS == (2021, 2022, 2023, 2024, 2025, 2026)
    assert SNAPSHOT_THROUGH_DATE == date(2026, 10, 28)


def test_dataset_names_are_locked() -> None:
    assert [str(dataset) for dataset in Dataset] == [
        "baw_raw",
        "baw_staging",
        "baw_intermediate",
        "baw_analytics",
        "baw_ops",
    ]


@pytest.mark.parametrize(
    ("target", "project", "bucket"),
    [
        (Target.DEV, "example-dev", "baw-example-dev"),
        (Target.PROD, "example-prod", "baw-example-prod"),
    ],
)
def test_each_target_reads_its_own_project(target: Target, project: str, bucket: str) -> None:
    env = {"GCP_PROJECT_DEV": "example-dev", "GCP_PROJECT_PROD": "example-prod"}

    settings = Settings.from_env(env, target)

    assert settings.gcp_project == project
    assert settings.gcs_bucket == bucket


@pytest.mark.parametrize(
    "env", [{}, {"GCP_PROJECT_PROD": "  "}, {"GCP_PROJECT_DEV": "example-dev"}]
)
def test_prod_without_a_project_is_rejected(env: dict[str, str]) -> None:
    with pytest.raises(ConfigError, match="GCP_PROJECT_PROD is not set"):
        Settings.from_env(env, Target.PROD)
