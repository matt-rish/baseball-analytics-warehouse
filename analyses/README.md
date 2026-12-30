# Analyses

These queries ask baseball questions of the published marts. They filter on `game_type = 'R'`, add
up counts before dividing, and follow the metric catalog.

| Query | Question |
| --- | --- |
| `times_through_the_order.sql` | Do pitchers lose velocity and miss fewer bats the second and third time through the order? |
| `platoon_splits.sql` | How large is the platoon advantage, and which matchup is weakest? |
| `count_leverage.sql` | How do pitch mix, velocity and chase rate change with the count? |
| `home_field.sql` | Do home teams hit and win more, and is that visible in hard-hit rate? |
| `hard_hit_and_results.sql` | Does hard contact separate hitters when batting average is still noisy? |

`findings.md` records what these queries returned for the 2026 regular season.

## Run them

Build a warehouse, then compile the analyses and run the compiled SQL. Without BigQuery:

```bash
uv run python scripts/local_warehouse.py --start 2026-04-01 --end 2026-04-30
BAW_DUCKDB_PATH=.cache/local.duckdb uv run dbt build --profiles-dir profiles --target ci
BAW_DUCKDB_PATH=.cache/local.duckdb uv run dbt compile --profiles-dir profiles --target ci
```

Until the data reaches 2026-10-28, `dbt build` ends with one failure,
`assert_snapshot_reaches_its_last_date`, and still publishes the models. Then run a compiled file,
for example `target/compiled/baw/analyses/platoon_splits.sql`, against the same DuckDB database.

On BigQuery, compile with `--target dev` or `--target prod` and run the compiled SQL there.
