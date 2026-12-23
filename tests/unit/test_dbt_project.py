import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]


def run_dbt(tmp_path: Path, *args: str, **variables: str) -> subprocess.CompletedProcess[str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GCP_PROJECT_")}
    env |= {
        # dbt loads .env from the working directory unless this is set.
        "PYTHON_DOTENV_DISABLED": "1",
        "BAW_DUCKDB_PATH": str(tmp_path / "ci.duckdb"),
        "DBT_LOG_PATH": str(tmp_path / "logs"),
        "DBT_TARGET_PATH": str(tmp_path / "target"),
        **variables,
    }
    return subprocess.run(
        ["dbt", "--no-use-colors", *args, "--profiles-dir", "profiles"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_models_land_in_the_dataset_they_name(tmp_path: Path) -> None:
    query = (
        "select '{{ generate_schema_name(\"baw_analytics\", none) }}' as configured, "
        "'{{ generate_schema_name(none, none) }}' as fallback"
    )

    result = run_dbt(
        tmp_path, "--quiet", "show", "--inline", query, "--output", "json", "--target", "ci"
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout)["show"] == [
        {"configured": "baw_analytics", "fallback": "baw_staging"}
    ]


@pytest.mark.parametrize(
    ("target", "variable"), [("dev", "GCP_PROJECT_DEV"), ("prod", "GCP_PROJECT_PROD")]
)
def test_bigquery_targets_require_their_own_project(
    tmp_path: Path, target: str, variable: str
) -> None:
    result = run_dbt(tmp_path, "parse", "--target", target)

    assert result.returncode != 0
    assert f"Env var required but not provided: '{variable}'" in result.stdout
