"""Compute the metrics of the catalog, and compare them with independent queries on the raw data."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from math import isclose
from pathlib import Path
from typing import Any, Protocol

import yaml

from baw.config import Dataset
from baw.warehouse import run_together

FOLDER = Path("metrics")
SEASON = 2026
"""The season that is compared in full."""

EXAMPLES = 3

Key = tuple[Any, ...]
Result = tuple[float | None, float]
"""A value and its sample."""


class Queryable(Protocol):
    def query(self, sql: str) -> list[dict[str, Any]]: ...


@dataclass(frozen=True, slots=True)
class Source:
    """One way to compute a metric, from a mart or a fact."""

    table: str
    entity: str
    value: str
    sample: str
    filter: str = "true"
    split_by: str = ""

    def sql(self, where: str, by: Sequence[str] = (), table: str = "") -> str:
        """Group by the entity of the check, or by any columns listed under `grain`."""
        columns = ", ".join(by or [self.entity])
        groups = f"{columns}, {self.split_by}" if self.split_by else columns
        return (
            f"select {groups}, {self.value.replace('{by}', columns)} as value, "
            f"{self.sample.replace('{by}', columns)} as sample "
            f"from {Dataset.ANALYTICS}.{table or self.table} "
            f"where ({where}) and ({self.filter}) group by {groups}"
        )


@dataclass(frozen=True, slots=True)
class Metric:
    name: str
    label: str
    definition: str
    formula: str
    grain: dict[str, tuple[str, ...]]
    """For each table, the columns to group by."""

    minimum_sample: int
    mart: Source
    fact: Source
    notes: str = ""


@dataclass(frozen=True, slots=True)
class Catalog:
    version: int
    default_filter: str
    metrics: tuple[Metric, ...]


@dataclass(frozen=True, slots=True)
class Comparison:
    metric: str
    scope: str
    compared: int
    differences: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return bool(self.compared) and not self.differences


def load_catalog(folder: Path = FOLDER) -> Catalog:
    content = yaml.safe_load((folder / "catalog.yml").read_text())
    return Catalog(
        version=content["version"],
        default_filter=content["default_filter"],
        metrics=tuple(_metric(entry) for entry in content["metrics"]),
    )


def _metric(entry: Mapping[str, Any]) -> Metric:
    sources = {name: Source(**entry[name]) for name in ("mart", "fact")}
    grain = {table: tuple(columns) for table, columns in entry["grain"].items()}
    return Metric(**{**entry, **sources, "grain": grain})


def reference_sql(metric: str, where: str, folder: Path = FOLDER) -> str:
    """Read the independent query of a metric. It uses the raw data only."""
    queries = folder / "reference"
    sql = (queries / f"{metric}.sql").read_text()
    shared = (queries / "_plate_appearances.sql").read_text()
    return sql.replace("{plate_appearances}", shared).replace("{where}", where)


def check_metrics(warehouse: Queryable, folder: Path = FOLDER) -> list[Comparison]:
    """Compare every metric for each player in a season and on a frozen date."""
    catalog = load_catalog(folder)
    frozen = yaml.safe_load((folder / "frozen_sample.yml").read_text())
    day = f"game_date = date '{frozen['game_date']}'"
    calls = []
    for metric in catalog.metrics:
        season = f"{catalog.default_filter} and season = {SEASON}"
        raw_season = f"{catalog.default_filter} and game_year = {SEASON}"
        for scope, source, where, raw_where in (
            (f"{SEASON} season, mart", metric.mart, season, raw_season),
            (f"{SEASON} season, fact", metric.fact, season, raw_season),
            (f"{frozen['game_date']}, fact", metric.fact, day, day),
        ):
            reference = reference_sql(metric.name, raw_where, folder)
            calls.append(
                partial(_compare, warehouse, metric.name, scope, source.sql(where), reference)
            )
        calls.append(
            partial(
                _compare_with_frozen,
                warehouse,
                metric.name,
                f"{frozen['game_date']}, frozen",
                metric.fact.sql(day, ["game_type"]),
                frozen["values"][metric.name],
            )
        )
    return run_together(calls)


def _compare(warehouse: Queryable, metric: str, scope: str, sql: str, reference: str) -> Comparison:
    return _comparison(metric, scope, _results(warehouse, sql), _results(warehouse, reference))


def _compare_with_frozen(
    warehouse: Queryable, metric: str, scope: str, sql: str, frozen: Iterable[Mapping[str, Any]]
) -> Comparison:
    expected = {_key(row): (row["value"], row["sample"]) for row in frozen}
    return _comparison(metric, scope, _results(warehouse, sql), expected, tolerance=1e-6)


def _results(warehouse: Queryable, sql: str) -> dict[Key, Result]:
    return {_key(row): (row["value"], row["sample"]) for row in warehouse.query(sql)}


def _key(row: Mapping[str, Any]) -> Key:
    return tuple(value for name, value in row.items() if name not in ("value", "sample"))


def _comparison(
    metric: str,
    scope: str,
    found: Mapping[Key, Result],
    expected: Mapping[Key, Result],
    tolerance: float = 1e-9,
) -> Comparison:
    # A player without any swing, for example, is missing from one side and empty on the other.
    found, expected = _with_a_sample(found), _with_a_sample(expected)
    keys = sorted(found.keys() | expected.keys(), key=str)
    differences = tuple(
        f"{' '.join(str(part) for part in key)}: "
        f"{_show(found.get(key))} instead of {_show(expected.get(key))}"
        for key in keys
        if not _same(found.get(key), expected.get(key), tolerance)
    )
    return Comparison(metric, scope, len(keys), differences)


def _with_a_sample(results: Mapping[Key, Result]) -> dict[Key, Result]:
    return {key: result for key, result in results.items() if result[1]}


def _same(found: Result | None, expected: Result | None, tolerance: float) -> bool:
    if found is None or expected is None or found[0] is None or expected[0] is None:
        return False
    return found[1] == expected[1] and isclose(found[0], expected[0], rel_tol=0, abs_tol=tolerance)


def _show(result: Result | None) -> str:
    return "nothing" if result is None else f"{result[0]} of {result[1]}"


def describe(comparison: Comparison) -> str:
    """One line for the command line."""
    status = "passed" if comparison.passed else "failed"
    line = f"{status:<8}{comparison.metric:<26}{comparison.scope:<20}{comparison.compared:>5}"
    if not comparison.compared:
        return f"{line}  nothing to compare"
    examples = "; ".join(comparison.differences[:EXAMPLES])
    return f"{line}  {len(comparison.differences)} differ: {examples}" if examples else line
