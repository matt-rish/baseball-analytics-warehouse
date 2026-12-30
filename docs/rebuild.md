# Rebuild production

How to build the whole warehouse from nothing, and the record of doing it.

## Steps

You need the project IDs in `.env` and a signed-in gcloud CLI, as the
[README](../README.md#run-it-on-google-cloud) describes. Run one command at a time.

```bash
set -a; source .env; set +a

# 1. Turn on the APIs, and create the datasets and the bucket.
scripts/cloud/bootstrap.sh prod

# 2. Extract, check and publish every month. This prints a run ID for each month that it loads.
uv run baw backfill --start 2021-01-01 --end 2026-10-28 --target prod
uv run baw freshness --target prod

# 3. Check a stored month again. Replace this run ID with one that step 2 printed.
export RUN_ID=20230801_20230831_20261230t211301z
uv run baw reconcile --run-id "$RUN_ID" --target prod

# 4. Build and test every model.
uv run dbt build --profiles-dir profiles --target prod --full-refresh

# 5. Compare the metrics with independent queries on the raw data.
uv run baw metrics --target prod

# 6. Publish the stored month again. Nothing should change.
uv run baw replay --run-id "$RUN_ID" --target prod
```

## Recorded run

These steps were run in production on 2026-12-30, from 18:17 to 18:21 Eastern time, copied from this
page and from a fresh clone of this repository. The months had been loaded earlier that day, as
described below, so step 2 skipped them.

| Step | Time | Result |
| --- | ---: | --- |
| 1. Set up | 7 s | Five datasets and the bucket: `exists` |
| 2. Load | 57 s | 70 months: `accepted before, skipped`. Last date 2026-10-28, 4,981,624 pitches |
| 3. Check a stored month | 22 s | 11 checks passed and one warned about game 717170, a reviewed exception |
| 4. Build | 1 min 45 s | `PASS=116 WARN=0 ERROR=0 SKIP=0` |
| 5. Compare the metrics | 8 s | 48 of 48 comparisons passed |
| 6. Publish the month again | 32 s | `unchanged`, 121,165 pitches, 0 dates changed |

## The load of 2026-12-30

The full snapshot was loaded, built and checked in the production project on 2026-12-30. It holds
every Statcast pitch from 2021 through 2026-10-28, the end of the 2026 World Series. The counts
below were read from production.

| What | Result |
| --- | --- |
| Months | 70 of 70 accepted |
| Pitches | 4,981,624 in 17,420 games, no key twice |
| Plate appearances | 1,311,636 |
| Last date | 2026-10-28, as expected |
| dbt | 116 of 116 seeds, models and tests pass |
| Metrics | All 12 equal the independent queries on the raw data, in all six regular seasons |
| MLB statistics | Every compared regular-season count is equal, for every batter and team |
| Replay | One stored month loaded again, nothing changed |

The load took about two and a half hours, because it asks Savant for no more than two days at a
time. If it is interrupted, the same command goes on after the last accepted month. The build takes
about two minutes.

The load did stop once, when a check failed for May 2022. Running the same command again would have
stopped there again, so the later months were loaded one by one while the cause was fixed. May 2022
was published last, from its stored files.

## Pitches per month

A 0 is a month without finished games. The snapshot ends in October 2026.

| Month | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Jan | 0 | 0 | 0 | 0 | 0 | 0 |
| Feb | 2,472 | 0 | 14,181 | 21,293 | 33,421 | 40,485 |
| Mar | 76,665 | 39,012 | 93,892 | 97,086 | 127,342 | 127,172 |
| Apr | 111,894 | 106,467 | 120,603 | 116,769 | 114,767 | 117,333 |
| May | 122,217 | 122,994 | 122,394 | 118,739 | 120,218 | 121,779 |
| Jun | 116,550 | 119,048 | 115,544 | 116,355 | 115,816 | 115,920 |
| Jul | 108,945 | 114,723 | 108,540 | 108,940 | 107,600 | 109,681 |
| Aug | 121,629 | 122,558 | 121,165 | 121,441 | 124,298 | 123,373 |
| Sep | 118,216 | 116,726 | 122,355 | 113,268 | 111,477 | 108,683 |
| Oct | 23,728 | 32,981 | 16,007 | 12,868 | 12,739 | 9,224 |
| Nov | 271 | 1,120 | 273 | 0 | 367 |  |
| Dec | 0 | 0 | 0 | 0 | 0 |  |
| **Total** | **802,587** | **775,629** | **834,954** | **826,759** | **868,045** | **873,650** |

## Seasons

| Season | Dates with games | Games | Pitches |
| --- | ---: | ---: | ---: |
| 2021 | 238 | 2,882 | 802,587 |
| 2022 | 222 | 2,739 | 775,629 |
| 2023 | 239 | 2,955 | 834,954 |
| 2024 | 242 | 2,940 | 826,759 |
| 2025 | 243 | 2,948 | 868,045 |
| 2026 | 241 | 2,956 | 873,650 |
| **Total** | **1,425** | **17,420** | **4,981,624** |

## Checks

Each month has to pass 12 checks before it is published. A warning is reported and accepted. A
failure stops the month. These are the results of the first attempt at each of the 70 months:

| Check | Passed | Warned | Failed |
| --- | ---: | ---: | ---: |
| `duplicate_keys` | 70 | 0 | 0 |
| `game_completeness` | 57 | 13 | 0 |
| `game_coverage` | 57 | 13 | 0 |
| `game_types` | 70 | 0 | 0 |
| `object_checksum` | 70 | 0 | 0 |
| `object_rows` | 70 | 0 | 0 |
| `reference_coverage` | 70 | 0 | 0 |
| `required_values` | 70 | 0 | 0 |
| `row_count` | 70 | 0 | 0 |
| `schema_fingerprint` | 70 | 0 | 0 |
| `source_schema` | 70 | 0 | 0 |
| `terminal_plate_appearance` | 69 | 0 | 1 |

**The failure** was May 2022. In game 662280, Savant left out the result of a plate appearance that
ended with a hit batter. The rule now takes the pitch description for the result. The stored month
was then published with `baw replay`, without asking Savant again, and passed all 12 checks.

**The warnings** are:

- `game_coverage`: the 13 months with a 0 above have no finished games.
- `game_completeness`: some games in 13 months differ from MLB's line score, for example by one
  half-inning. Preseason games are not always fully recorded, so those are accepted. The other four
  are the reviewed exceptions below.

| Month | Preseason games | Reviewed exceptions |
| --- | ---: | ---: |
| Feb 2021 | 11 | 0 |
| Mar 2021 | 91 | 0 |
| Mar 2022 | 2 | 0 |
| Jul 2022 | 0 | 1 |
| Mar 2023 | 2 | 0 |
| Aug 2023 | 0 | 1 |
| Sep 2023 | 0 | 1 |
| Feb 2024 | 3 | 0 |
| Mar 2024 | 5 | 0 |
| Feb 2025 | 2 | 0 |
| Mar 2025 | 1 | 0 |
| Jul 2025 | 0 | 1 |
| Mar 2026 | 1 | 0 |
| **Total** | **118** | **4** |

Apart from May 2022, every other check passed in every month.

## Reviewed exceptions

These games count toward the standings or are an All-Star Game, so a difference from MLB's line
score would stop the month. Each one was looked up, and is accepted with exactly this difference.
The published scores come from MLB, so they are right.

| Game | Date | Difference | Reason |
| ---: | --- | --- | --- |
| 663053 | 2022-07-08 | score 1-1 instead of 1-2 | the winning run scored on a balk, which Savant does not list |
| 717170 | 2023-08-01 | score 6-6 instead of 6-7 | the winning run scored on a balk, which Savant does not list |
| 716704 | 2023-09-05 | score 6-6 instead of 6-7 | the winning run scored on a balk, which Savant does not list |
| 778566 | 2025-07-15 | score 6-6 instead of 6-7 | the tied All-Star Game was decided by a home run swing-off |

## Build

The first build stopped at one test, and the comparison with MLB then found one more mistake. Both
were fixed, with a test, before the final build:

- On 18 pitches, Savant's result code says that the ball was in play, but its description does not.
  Most are outs for batter interference. They are no longer counted as batted balls.
- Two batters reached base because a fielder interfered. That is not an at-bat, but Savant lists it
  like any other error, which is an at-bat. They are no longer counted as at-bats.

## Metrics

`baw metrics` compares each of the 12 metrics with a separate query on the raw data, for every
player of the 2026 season and for all games of 2026-04-01. It also compares that date with stored
numbers. All 48 comparisons are equal. The same check was then run for each season from 2021 to
2025, and all of those are equal too: 24 comparisons per season, one with the marts and one with the
facts for each metric. A season here is the regular season, which is the default of the catalog.

## Comparison with MLB

`tbl_player_season` and `tbl_team_game` were compared with MLB's own regular-season statistics:
plate appearances, at-bats, hits, doubles, triples, home runs, total bases, walks, strikeouts, hit
batters and sacrifice flies, and for teams also runs, games and wins.

| Season | Batters | Teams | Counts that differ |
| --- | ---: | ---: | ---: |
| 2021 | 1,049 | 30 | 0 |
| 2022 | 693 | 30 | 0 |
| 2023 | 656 | 30 | 0 |
| 2024 | 651 | 30 | 0 |
| 2025 | 673 | 30 | 0 |
| 2026 | 662 | 30 | 0 |

The rates were compared for the 4,368 batter seasons with an at-bat:

- Batting average, on-base percentage and slugging percentage are equal to three decimals.
- OPS is equal when it is added up as MLB does, from the two rounded rates. The warehouse adds the
  exact rates, which differs by .001 in 945 batter seasons.

The other 16 batter seasons have no at-bat. The warehouse leaves a rate empty when there is nothing
to divide by. MLB uses .000 instead, also when it adds up OPS.

## Replay

August 2023 was loaded again from the files stored on the day of the load: 121,165 pitches,
`unchanged`, 0 dates changed. No partition of the raw table was modified.
