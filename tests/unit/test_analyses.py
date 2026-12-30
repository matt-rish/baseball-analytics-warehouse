"""The example analyses compile against the warehouse and return the columns they promise."""

import sys
from pathlib import Path

import duckdb
import pytest

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "tests"))

from ci_warehouse import build  # noqa: E402
from test_dbt_project import run_dbt  # noqa: E402

ANALYSES = {
    "times_through_the_order": {
        "times_through_order",
        "pitches",
        "whiff_rate",
        "on_base_plus_slugging",
    },
    "platoon_splits": {"platoon", "plate_appearances", "on_base_plus_slugging", "hard_hit_rate"},
    "count_leverage": {"balls", "strikes", "fastball_share", "chase_rate"},
    "home_field": {"is_home", "runs_per_game", "on_base_plus_slugging", "win_rate"},
    "hard_hit_and_results": {"section", "batters", "hard_hit_rate", "on_base_plus_slugging"},
}


@pytest.fixture(scope="module")
def compiled(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("analyses")
    build(folder / "ci.duckdb")
    built = run_dbt(folder, "build", "--target", "ci")
    assert built.returncode == 0, built.stdout[-3000:]
    compiled_result = run_dbt(folder, "compile", "--target", "ci")
    assert compiled_result.returncode == 0, compiled_result.stdout + compiled_result.stderr
    return folder


@pytest.mark.parametrize("name", ANALYSES)
def test_analysis_runs_on_the_ci_warehouse(compiled: Path, name: str) -> None:
    sql = (compiled / "target/compiled/baw/analyses" / f"{name}.sql").read_text()
    with duckdb.connect(str(compiled / "ci.duckdb"), read_only=True) as connection:
        result = connection.execute(sql)
        columns = {column[0] for column in result.description}
        rows = result.fetchall()

    assert ANALYSES[name] <= columns
    assert rows
