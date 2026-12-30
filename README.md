# baseball-analytics-warehouse

A rebuildable MLB Statcast warehouse for the 2021–2026 seasons: Python ingestion, a dbt star
schema in BigQuery, a governed metric catalog, and example analyses. Work in progress.

```
Baseball Savant + MLB Stats API
        │
        ▼
 extract to Parquet  →  reconcile  →  baw_raw
                                      │
                                      ▼
                     dbt staging → facts and dimensions → metric marts
                                      │
                                      ▼
                     catalog checks and analyses
```

## Develop

Requires [uv](https://docs.astral.sh/uv/). These checks run offline, with no cloud credentials:

```bash
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run pytest
uv run dbt parse --profiles-dir profiles --target ci
uv run python tests/ci_warehouse.py target/ci.duckdb
uv run dbt build --profiles-dir profiles --target ci
```

The `ci` target builds in DuckDB, on a few made-up games that the real pipeline has loaded. The
`dev` and `prod` targets build in BigQuery and read their project IDs from the environment. Copy
`.env.example` to `.env`, fill in your project IDs, then run:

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

## Load the warehouse

After the cloud setup, `backfill` extracts a date range one month at a time, checks it, and
publishes it to `baw_raw`. Months that were already accepted are skipped, so it can be stopped and
started again. Commands use the dev project unless told otherwise with `--target prod`:

```bash
uv run --env-file .env baw backfill --start 2026-04-01 --end 2026-04-01
```

Run one command at a time. `backfill` prints a run ID, which the next two commands take. `replay`
publishes a stored run again without asking the sources for anything, and changes nothing if the
data already matches. `reconcile` only runs the checks:

```bash
uv run --env-file .env baw replay --run-id "$RUN_ID"
uv run --env-file .env baw reconcile --run-id "$RUN_ID"
```

`freshness` shows the last published date, and fails until the data reaches 2026-10-28:

```bash
uv run --env-file .env baw freshness
```

The outcome of every backfill and replay that finishes is kept in `baw_ops.ingestion_runs`, and
every check result in `baw_ops.ingestion_reconciliation`.

## Build the models

dbt reads the published tables in `baw_raw`. It keeps cleaned views in `baw_staging`, and publishes
facts, dimensions and metric marts to `baw_analytics`:

```bash
uv run --env-file .env dbt build --profiles-dir profiles --target dev --full-refresh
```

That builds every date. Until the data reaches 2026-10-28, the build ends with one failure,
`assert_snapshot_reaches_its_last_date`, but still publishes everything.

After loading or replaying more dates, give the range that changed. The two facts then replace only
those dates. A check of their main columns fails the build if another date has changed as well.
After a change to a model or a seed, use `--full-refresh`.

```bash
uv run --env-file .env dbt build --profiles-dir profiles --target dev \
  --vars '{start_date: 2026-04-01, end_date: 2026-04-30}'
```

## Check the metrics

`metrics/catalog.yml` defines the 12 metrics: what each one means, how it is calculated, what it can
be grouped by, and the smallest sample worth showing. This command calculates every one of them for
each player of the 2026 season, and for all games of 2026-04-01:

```bash
uv run --env-file .env baw metrics --target dev
```

It compares `tbl_player_season`, `tbl_pitch_type_count` and the two facts with the queries in
`metrics/reference/`. Those read only the raw data and share no code or word list with the models,
so a mistake in how a metric is calculated shows up as a difference. The numbers of 2026-04-01 are
also compared with the ones frozen in `metrics/frozen_sample.yml`.

## Analyse the warehouse

`analyses/` holds five queries: times through the order, platoon splits, count leverage, home
field, and hard-hit rate against results. `analyses/findings.md` records what they returned for
the 2026 regular season. The same models can be built in DuckDB, with no cloud credentials:

```bash
uv run python scripts/local_warehouse.py --start 2026-04-01 --end 2026-04-30
BAW_DUCKDB_PATH=.cache/local.duckdb uv run dbt build --profiles-dir profiles --target ci
```

Until the data reaches 2026-10-28, that build ends with one failure,
`assert_snapshot_reaches_its_last_date`, and still publishes the models.
