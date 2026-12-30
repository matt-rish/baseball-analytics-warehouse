# baseball-analytics-warehouse

Every MLB Statcast pitch from 2021 to 2026 in a BigQuery warehouse that can be rebuilt from scratch.
Python loads and checks the data, dbt models it as a star schema, and a catalog defines 12 metrics
that are each checked against independent SQL.

| In production | |
| --- | --- |
| Coverage | 2021 through 2026-10-28, all game types |
| Pitches | 4,981,624 in 17,420 games, including 15,580 automatic balls and strikes |
| Plate appearances | 1,311,636 |
| Compared with MLB | All 11 regular-season batting counts are equal, for 4,384 batter seasons and 180 team seasons |

[docs/rebuild.md](docs/rebuild.md) records the load and every check behind these numbers.

## How it works

```mermaid
flowchart LR
    savant[Baseball Savant<br/>pitches] --> extract
    mlb[MLB Stats API<br/>games, teams, players, venues] --> extract
    extract[Extract<br/>typed Parquet and manifest] --> store[(Cloud Storage)]
    store --> load[Load tables<br/>one set per run]
    load --> checks{12 checks}
    checks -- failed --> stop[Nothing is published]
    checks -- passed --> raw[(baw_raw)]
    raw --> staging[baw_staging] --> intermediate[baw_intermediate] --> marts[(baw_analytics<br/>facts, dimensions, marts)]
    marts --> metrics[12 metrics]
    raw -. independent SQL .-> metrics
```

- **Rebuildable.** Every extract is stored once, with checksums, and never overwritten. `baw replay`
  loads a stored month again without asking the sources, and changes nothing if the data is the
  same.
- **Checked before it is published.** A month reaches `baw_raw` in one transaction, and only if 12
  named checks pass. They compare it with MLB's schedule and line scores, among other things.
- **Checked after it is modeled.** `baw metrics` compares each metric with a query that reads only
  the raw data and shares no code or word list with the models. A mistake on one side shows up as a
  difference.
- **Testable without the cloud.** The whole pipeline and all models also run on DuckDB, with made-up
  games that cover the odd cases. CI needs no credentials.

## What it shows

The [example analyses](analyses/README.md) answer five questions with the published tables. Three of
them:

- The four-seam fastball got faster every season, from 93.7 mph in 2021 to 94.8 mph in 2026.
- Sweepers grew from 2.4% to 8.3% of all pitches.
- Yordan Alvarez had the best batting line of 2026, with an OPS of 1.033.

## Where things are

| Folder | What it holds |
| --- | --- |
| [`src/baw`](src/baw) | The `baw` command: extract, load, check, publish, replay |
| [`models`](models/README.md) | dbt models, their grains, keys and rules |
| [`seeds`](seeds) | What each Savant description and event counts as |
| [`metrics`](metrics/catalog.yml) | The metric catalog and its independent queries |
| [`analyses`](analyses/README.md) | Five example analyses and their findings |
| [`docs`](docs/rebuild.md) | How to rebuild production, and the record of doing it |
| [`tests`](tests) | Python tests, dbt data tests, and the made-up games |

Built with Python 3.12, uv, dbt Core, BigQuery, Cloud Storage, DuckDB, pytest, ruff, mypy and GitHub
Actions.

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

The `ci` target builds in DuckDB, on a few made-up games that the real pipeline has loaded. To
browse the models, their columns and how they depend on each other, generate the dbt docs and open
them:

```bash
uv run dbt docs generate --profiles-dir profiles --target ci
uv run dbt docs serve --profiles-dir profiles --target ci
```

To download one day of real data to local Parquet files, with a manifest of row counts and
checksums, you need network access but no credentials:

```bash
uv run baw extract --start 2026-04-01 --end 2026-04-01 --output .cache/extracts
```

## Run it on Google Cloud

You need a Google Cloud project with billing and the [gcloud
CLI](https://cloud.google.com/sdk/docs/install). Copy `.env.example` to `.env`, fill in your project
IDs, and sign in:

```bash
gcloud auth login
gcloud auth application-default login
```

Commands use the dev project unless told otherwise with `--target prod`. `uv run --env-file .env baw
config` shows which project and bucket that is. Turn on the two APIs, and create the five datasets
and the private bucket. The script is safe to run again:

```bash
set -a; source .env; set +a
scripts/cloud/bootstrap.sh dev
```

Then load one day, build the models, and check the metrics:

```bash
uv run --env-file .env baw backfill --start 2026-04-01 --end 2026-04-01
uv run --env-file .env dbt build --profiles-dir profiles --target dev --full-refresh
uv run --env-file .env baw metrics
```

Until the data reaches 2026-10-28, the build ends with one failure,
`assert_snapshot_reaches_its_last_date`, but still publishes everything.
[docs/rebuild.md](docs/rebuild.md) has the steps for all six seasons.

### Loading

`backfill` extracts a date range one month at a time, checks it, and publishes it to `baw_raw`.
Months that were already accepted are skipped, so it can be stopped and started again. Run one
command at a time.

`backfill` prints a run ID, which the next two commands take. `reconcile` only runs the checks.
`replay` publishes a stored run again:

```bash
uv run --env-file .env baw reconcile --run-id "$RUN_ID"
uv run --env-file .env baw replay --run-id "$RUN_ID"
```

`freshness` shows the last published date, and fails until the data reaches 2026-10-28:

```bash
uv run --env-file .env baw freshness
```

The outcome of every backfill and replay that finishes is kept in `baw_ops.ingestion_runs`, and
every check result in `baw_ops.ingestion_reconciliation`.

### Building

`--full-refresh` builds every date. Use it the first time, and after a change to a model or a seed.
After loading or replaying more dates, give the range that changed instead. The two facts then
replace only those dates, and the build fails if another date has changed as well:

```bash
uv run --env-file .env dbt build --profiles-dir profiles --target dev \
  --vars '{start_date: 2026-04-01, end_date: 2026-04-30}'
```

### Checking

`baw metrics` calculates the 12 metrics for each player of the 2026 season, and for all games of
2026-04-01, and compares them with the queries in `metrics/reference/`. The numbers of 2026-04-01
are also compared with the ones frozen in `metrics/frozen_sample.yml`:

```bash
uv run --env-file .env baw metrics
```

The cloud tests check the BigQuery and Cloud Storage code against the dev project. They write a few
small files and temporary tables, then remove them:

```bash
uv run --env-file .env pytest tests/cloud
```

## Limits

- The snapshot is fixed. It ends with the 2026 World Series and is not updated.
- `tbl_player_season` covers batting only.
- Preseason games are not always fully recorded at the source. Metrics use the regular season by
  default.

The pitches come from [Baseball Savant](https://baseballsavant.mlb.com), and the games, teams,
players and venues from the MLB Stats API. Their terms of use apply to the data. This project is not
affiliated with MLB.
