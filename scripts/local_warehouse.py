"""Load a date range into DuckDB, so the models and analyses can run without BigQuery.

uv run python scripts/local_warehouse.py --start 2026-04-01 --end 2026-04-30
BAW_DUCKDB_PATH=.cache/local.duckdb uv run dbt build --profiles-dir profiles --target ci
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "unit"))

from duckdb_warehouse import DuckDBWarehouse  # noqa: E402

from baw.service import Pipeline  # noqa: E402
from baw.sources import HttpClient, MlbStats, Savant  # noqa: E402
from baw.store import LocalStore  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", required=True, type=date.fromisoformat)
    parser.add_argument("--end", required=True, type=date.fromisoformat)
    parser.add_argument("--output", type=Path, default=Path(".cache/local.duckdb"))
    parser.add_argument("--extracts", type=Path, default=Path(".cache/extracts"))
    args = parser.parse_args()

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.unlink(missing_ok=True)
    warehouse = DuckDBWarehouse(str(args.output))
    pipeline = Pipeline(
        LocalStore(args.extracts), warehouse, Savant(HttpClient()), MlbStats(HttpClient())
    )
    try:
        for outcome in pipeline.backfill(args.start, args.end):
            print(outcome)
        print(pipeline.freshness())
    finally:
        warehouse.connection.close()
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
