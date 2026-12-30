"""The metric catalog, and its comparison with independent queries on the raw data."""

import re
import shutil
import sys
from pathlib import Path
from typing import Any

import duckdb
import pytest
import yaml

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "tests"))

from ci_warehouse import build  # noqa: E402
from test_dbt_project import run_dbt  # noqa: E402

from baw.metrics import (  # noqa: E402
    Comparison,
    Metric,
    check_metrics,
    describe,
    load_catalog,
    reference_sql,
)

FOLDER = ROOT / "metrics"
CATALOG = load_catalog(FOLDER)
NAMES = [
    "pitch_count",
    "pitch_usage_rate",
    "average_release_velocity",
    "strike_rate",
    "whiff_rate",
    "chase_rate",
    "plate_appearances",
    "batting_average",
    "on_base_percentage",
    "slugging_percentage",
    "ops",
    "hard_hit_rate",
]
MINIMUM_SAMPLES = [1, 100, 50, 100, 50, 50, 1, 50, 50, 50, 50, 25]


class Warehouse:
    """The CI warehouse, with the one method that the checks need."""

    def __init__(self, path: Path) -> None:
        self._path = str(path)

    def query(self, sql: str) -> list[dict[str, Any]]:
        with duckdb.connect(self._path) as connection:
            result = connection.execute(sql)
            names = [column[0] for column in result.description]
            return [dict(zip(names, row, strict=True)) for row in result.fetchall()]

    def run(self, sql: str) -> None:
        with duckdb.connect(self._path) as connection:
            connection.execute(sql)


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("metrics")
    build(folder / "ci.duckdb")
    assert run_dbt(folder, "build", "--target", "ci").returncode == 0
    return folder / "ci.duckdb"


@pytest.fixture
def warehouse(built: Path, tmp_path: Path) -> Warehouse:
    return Warehouse(Path(shutil.copy(built, tmp_path)))


def failures(warehouse: Warehouse) -> set[str]:
    """The metrics that differ, apart from the frozen numbers, which are those of real games."""
    return {
        comparison.metric
        for comparison in check_metrics(warehouse, FOLDER)
        if not comparison.passed and not comparison.scope.endswith("frozen")
    }


def test_catalog_has_the_twelve_metrics() -> None:
    assert CATALOG.version == 1
    assert CATALOG.default_filter == "game_type = 'R'"
    assert [metric.name for metric in CATALOG.metrics] == NAMES
    assert [metric.minimum_sample for metric in CATALOG.metrics] == MINIMUM_SAMPLES


@pytest.mark.parametrize("metric", CATALOG.metrics, ids=lambda metric: metric.name)
def test_every_entry_is_complete(metric: Metric) -> None:
    assert metric.label and metric.definition and metric.formula and metric.grain
    assert (FOLDER / "reference" / f"{metric.name}.sql").exists()


@pytest.mark.parametrize("metric", CATALOG.metrics, ids=lambda metric: metric.name)
def test_every_grain_can_be_computed(warehouse: Warehouse, metric: Metric) -> None:
    """Alone and together, on every table that the catalog lists."""
    assert metric.mart.table in metric.grain
    assert metric.fact.table in metric.grain
    for table, columns in metric.grain.items():
        source = metric.fact if table == metric.fact.table else metric.mart
        for by in [*([column] for column in columns), columns]:
            rows = warehouse.query(source.sql(CATALOG.default_filter, by, table))
            assert rows and set(by) <= rows[0].keys(), (table, by)


@pytest.mark.parametrize("metric", CATALOG.metrics, ids=lambda metric: metric.name)
def test_every_table_gives_the_same_result(warehouse: Warehouse, metric: Metric) -> None:
    results = [
        sorted(
            (row["season"], row.get(source.split_by), pytest.approx(row["value"]), row["sample"])
            for row in warehouse.query(source.sql(CATALOG.default_filter, ["season"], table))
        )
        for table in metric.grain
        for source in [metric.fact if table == metric.fact.table else metric.mart]
    ]

    assert all(result == results[0] for result in results)


def test_pitch_shares_add_up_in_every_group(warehouse: Warehouse) -> None:
    [usage] = [metric for metric in CATALOG.metrics if metric.name == "pitch_usage_rate"]
    by = ["pitcher_id", "balls", "strikes"]

    for source in (usage.mart, usage.fact):
        rows = warehouse.query(source.sql(CATALOG.default_filter, by))
        shares: dict[tuple[Any, ...], float] = {}
        for row in rows:
            key = tuple(row[column] for column in by)
            shares[key] = shares.get(key, 0) + row["value"]
        assert len(shares) > 2
        assert all(share == pytest.approx(1) for share in shares.values())
    assert all("pitch_type" not in columns for columns in usage.grain.values())


@pytest.mark.parametrize("metric", CATALOG.metrics, ids=lambda metric: metric.name)
def test_references_read_only_the_raw_data(metric: Metric) -> None:
    sql = reference_sql(metric.name, "true", FOLDER)

    assert set(re.findall(r"baw_\w+\.\w+", sql)) == {"baw_raw.statcast"}
    assert "{" not in sql
    # The flags of this project would repeat its mistakes.
    assert not re.search(r"is_(swing|whiff|strike|hit|walk|automatic|hard_hit)\b", sql)


def test_every_metric_equals_its_reference(warehouse: Warehouse) -> None:
    comparisons = check_metrics(warehouse, FOLDER)

    assert len(comparisons) == 12 * 4
    assert failures(warehouse) == set()
    assert all(comparison.compared for comparison in comparisons)
    pitchers = {item.scope: item.compared for item in comparisons if item.metric == "pitch_count"}
    assert pitchers["2026 season, fact"] == 2
    assert pitchers["2026-04-01, fact"] == 1


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        pytest.param(
            "update baw_analytics.fct_pitches set is_whiff = is_swing",
            {"whiff_rate"},
            id="whiffs",
        ),
        pytest.param(
            "update baw_analytics.fct_pitches set is_swing = true",
            {"whiff_rate", "chase_rate"},
            id="swings",
        ),
        pytest.param(
            "update baw_analytics.fct_pitches set is_strike = is_swing",
            {"strike_rate"},
            id="strikes",
        ),
        pytest.param(
            "update baw_analytics.fct_pitches set is_automatic = false",
            {"pitch_count", "strike_rate"},
            id="automatic calls",
        ),
        pytest.param(
            "update baw_analytics.fct_plate_appearances set is_at_bat = true",
            {"batting_average", "on_base_percentage", "slugging_percentage", "ops"},
            id="at-bats",
        ),
        pytest.param(
            "update baw_analytics.fct_plate_appearances set batter_id = pitcher_id",
            set(NAMES[6:]),
            id="batters",
        ),
        pytest.param(
            "update baw_analytics.tbl_player_season set hard_hit_balls = hard_hit_balls + 1",
            {"hard_hit_rate"},
            id="one mart",
        ),
        pytest.param(
            "update baw_analytics.tbl_pitch_type_count set pitches = pitches + 1 "
            "where pitch_type = 'SL'",
            {"pitch_count", "pitch_usage_rate", "strike_rate"},
            id="one pitch type",
        ),
        pytest.param(
            "update baw_analytics.tbl_pitch_type_count set release_speed_total = 0",
            {"average_release_velocity"},
            id="speeds",
        ),
        pytest.param(
            "update baw_analytics.tbl_pitch_type_count "
            "set release_speed_total = release_speed_total + 0.0001",
            {"average_release_velocity"},
            id="a tiny difference",
        ),
        pytest.param(
            "update baw_analytics.fct_plate_appearances set batter_id = 1005 "
            "where batter_id = 1004",
            {
                "plate_appearances",
                "batting_average",
                "on_base_percentage",
                "slugging_percentage",
                "ops",
            },
            id="strikeout of a pinch hitter",
        ),
        pytest.param(
            "update baw_analytics.fct_plate_appearances set is_at_bat = true "
            "where batter_id = 1006",
            {"batting_average", "on_base_percentage", "slugging_percentage", "ops"},
            id="shift violation",
        ),
        pytest.param(
            "update baw_analytics.fct_plate_appearances set is_at_bat = true "
            "where batter_id = 1009",
            {"batting_average", "on_base_percentage", "slugging_percentage", "ops"},
            id="interference by a fielder",
        ),
        pytest.param(
            "delete from baw_analytics.fct_plate_appearances where batter_id = 1007",
            {"plate_appearances", "on_base_percentage"},
            id="hit batter without a result",
        ),
        pytest.param(
            "delete from baw_analytics.tbl_player_season", set(NAMES[6:]), id="empty mart"
        ),
        pytest.param(
            "delete from baw_analytics.tbl_player_season where batter_id = 1001",
            set(NAMES[6:]),
            id="missing player",
        ),
        pytest.param(
            # Every rate stays the same, but its sample doubles.
            "insert into baw_analytics.tbl_pitch_type_count "
            "from baw_analytics.tbl_pitch_type_count",
            set(NAMES[:6]),
            id="rows twice",
        ),
    ],
)
def test_wrong_classification_is_noticed(
    warehouse: Warehouse, change: str, expected: set[str]
) -> None:
    warehouse.run(change)

    assert failures(warehouse) == expected


def test_wrong_rule_in_a_seed_is_noticed(warehouse: Warehouse, tmp_path: Path) -> None:
    """The tests of the marts still pass, because the marts trust the seed."""
    warehouse.run(
        "update baw_intermediate.pitch_descriptions set is_whiff = false "
        "where description = 'foul_tip'"
    )

    built = run_dbt(
        tmp_path, "build", "--target", "ci", "--full-refresh", "--select", "path:models/marts"
    )

    assert "ERROR=0" in built.stdout
    assert failures(warehouse) == {"whiff_rate"}


def test_frozen_numbers_are_compared(warehouse: Warehouse, tmp_path: Path) -> None:
    """The made-up games of the same date give other numbers, so freeze those first."""
    folder = tmp_path / "metrics"
    shutil.copytree(FOLDER, folder)
    day = "game_date = date '2026-04-01'"
    frozen = {
        metric.name: warehouse.query(metric.fact.sql(day, ["game_type"]))
        for metric in CATALOG.metrics
    }
    content = {"game_date": "2026-04-01", "values": frozen}
    (folder / "frozen_sample.yml").write_text(yaml.safe_dump(content))
    assert all(comparison.passed for comparison in check_metrics(warehouse, folder))

    frozen["whiff_rate"][0]["value"] += 0.001
    (folder / "frozen_sample.yml").write_text(yaml.safe_dump(content))

    failed = [item for item in check_metrics(warehouse, folder) if not item.passed]
    assert [(item.metric, item.scope) for item in failed] == [("whiff_rate", "2026-04-01, frozen")]


def test_frozen_sample_covers_every_metric() -> None:
    frozen = yaml.safe_load((FOLDER / "frozen_sample.yml").read_text())

    assert list(frozen["values"]) == NAMES
    assert str(frozen["game_date"]) == "2026-04-01"
    assert sum(row["value"] for row in frozen["values"]["pitch_usage_rate"]) == pytest.approx(1)


def test_nothing_to_compare_is_a_failure() -> None:
    empty = Comparison("ops", "2026 season, mart", 0, ())

    assert not empty.passed
    assert "nothing to compare" in describe(empty)


def test_long_lists_of_differences_are_shortened() -> None:
    line = describe(Comparison("ops", "2026 season, mart", 9, ("a", "b", "c", "d")))

    assert line.startswith("failed")
    assert line.endswith("4 differ: a; b; c")
