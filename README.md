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

## Extract

Download pitches and reference data for a date range into local Parquet files, with a manifest of
row counts and checksums. This needs network access but no cloud credentials:

```bash
uv run baw extract --start 2026-04-01 --end 2026-04-01 --output .cache/extracts
```

## Cloud setup

Needs a Google Cloud project with billing, the
[gcloud CLI](https://cloud.google.com/sdk/docs/install), and your project IDs in `.env`. Sign in,
then turn on the BigQuery and Cloud Storage APIs and create the five datasets and the private
bucket that holds the extracts. It is safe to run the script again:

```bash
gcloud auth login
gcloud auth application-default login
set -a; source .env; set +a
scripts/cloud/bootstrap.sh dev
```

Check the BigQuery and Cloud Storage code against the dev project. This writes a few
small files and temporary tables, then removes them:

```bash
uv run --env-file .env pytest tests/cloud
```
