"""Runs the real script against stand-in `gcloud` and `bq` commands."""

import os
import subprocess
from pathlib import Path

import pytest

from baw.config import LOCATION, Dataset, Settings, Target

SCRIPT = Path(__file__).parents[2] / "scripts/cloud/bootstrap.sh"

# Logs each call. A "show" or "describe" succeeds only for something already created.
STAND_IN = """#!/usr/bin/env bash
echo "$(basename "$0") $*" >> "$STATE/calls"
for word in "$@"; do case "$word" in *baw*) name="${word//[^a-z0-9_-]/_}" ;; esac; done
case " $* " in
  *" show "*|*" describe "*) test -e "$STATE/$name" ;;
  *" mk "*|*" create "*)
    # Like the real `bq`, print errors to standard output.
    if [ -n "${DENY:-}" ]; then echo "Access Denied: $name"; exit 1; fi
    touch "$STATE/$name"
    ;;
esac
"""


@pytest.fixture
def cloud(tmp_path: Path) -> Path:
    for command in ("gcloud", "bq"):
        path = tmp_path / command
        path.write_text(STAND_IN)
        path.chmod(0o755)
    return tmp_path


def bootstrap(cloud: Path, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
    path = f"{cloud}:{os.environ['PATH']}"
    return subprocess.run(
        [str(SCRIPT), *args],
        env={"PATH": path, "STATE": str(cloud), **env},
        capture_output=True,
        text=True,
        check=False,
    )


def test_creates_every_dataset_and_the_bucket(cloud: Path) -> None:
    result = bootstrap(cloud, "dev", GCP_PROJECT_DEV="example-dev")

    assert result.returncode == 0, result.stderr
    calls = (cloud / "calls").read_text().splitlines()
    created = [call.rsplit(":", 1)[1] for call in calls if " mk " in call]
    assert created == list(Dataset)
    assert all(f"--location={LOCATION}" in call for call in calls if " mk " in call)
    [bucket] = [call for call in calls if "buckets create" in call]
    settings = Settings.from_env({"GCP_PROJECT_DEV": "example-dev"}, Target.DEV)
    assert f"gs://{settings.gcs_bucket} " in bucket
    assert f"--location={LOCATION}" in bucket
    assert "--public-access-prevention" in bucket


def test_every_call_names_the_chosen_project(cloud: Path) -> None:
    result = bootstrap(
        cloud, "prod", GCP_PROJECT_DEV="example-dev", GCP_PROJECT_PROD="example-prod"
    )

    assert result.returncode == 0, result.stderr
    calls = (cloud / "calls").read_text().splitlines()
    assert calls
    assert all(
        "--project=example-prod" in call or "--project_id=example-prod" in call for call in calls
    )
    assert not any("example-dev" in call for call in calls)


def test_reason_for_a_failure_is_shown(cloud: Path) -> None:
    result = bootstrap(cloud, "dev", GCP_PROJECT_DEV="example-dev", DENY="1")

    assert result.returncode != 0
    assert "Access Denied" in result.stderr


def test_second_run_creates_nothing(cloud: Path) -> None:
    bootstrap(cloud, "dev", GCP_PROJECT_DEV="example-dev")
    (cloud / "calls").unlink()

    result = bootstrap(cloud, "dev", GCP_PROJECT_DEV="example-dev")

    assert result.returncode == 0, result.stderr
    calls = (cloud / "calls").read_text()
    assert " mk " not in calls
    assert " create " not in calls
    assert result.stdout.count(": exists") == len(Dataset) + 1


@pytest.mark.parametrize(
    ("args", "env", "message"),
    [
        ((), {}, "usage:"),
        (("staging",), {}, "usage:"),
        (("prod",), {"GCP_PROJECT_DEV": "example-dev"}, "GCP_PROJECT_PROD: is not set"),
    ],
)
def test_stops_before_any_cloud_call_without_a_clear_target(
    cloud: Path, args: tuple[str, ...], env: dict[str, str], message: str
) -> None:
    result = bootstrap(cloud, *args, **env)

    assert result.returncode != 0
    assert message in result.stderr
    assert not (cloud / "calls").exists()
