# baseball-analytics-warehouse

A rebuildable MLB Statcast warehouse for the 2021–2026 seasons: Python ingestion, a dbt star
schema in BigQuery, and a governed metric catalog. Work in progress.

## Develop

Requires [uv](https://docs.astral.sh/uv/). These checks run offline, with no cloud credentials:

```bash
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run pytest
uv run dbt parse --profiles-dir profiles --target ci
uv run dbt build --profiles-dir profiles --target ci
```

The `ci` target builds in DuckDB. The `dev` and `prod` targets build in BigQuery and read their
project IDs from the environment. Copy `.env.example` to `.env`, fill in your project IDs,
then run:

```bash
uv run --env-file .env baw config --target dev
```
