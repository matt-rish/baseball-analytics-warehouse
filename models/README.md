# Models

How the raw tables become facts, dimensions and marts, what one row of each table means, and the
rules that decide what counts.

## Layers

| Dataset | Models | What happens there |
| --- | --- | --- |
| `baw_raw` | Loaded by `baw backfill` | Source data, unchanged: pitches with their 119 Savant columns, and MLB's games, teams, players and venues. Each row names the run that loaded it |
| `baw_staging` | `stg_*` views | Clear names and types, one view per source table. One repair: a hit batter whose result Savant left out |
| `baw_intermediate` | `int_*` views and two seeds | The rules: which team bats, what a pitch or plate appearance counts as |
| `baw_analytics` | `fct_*`, `dim_*`, `tbl_*` | The published tables. Every column has a type and a description, and every key is tested |

Use only `baw_analytics`. The other datasets can change without notice.

## Published tables

| Table | One row per | Key |
| --- | --- | --- |
| `fct_pitches` | Pitch | `pitch_key` |
| `fct_plate_appearances` | Official plate appearance | `plate_appearance_key` |
| `dim_game` | Scheduled game, including cancelled ones | `game_pk` |
| `dim_player` | Player | `player_id` |
| `dim_team` | Team and season | `team_season_key` |
| `dim_venue` | Ballpark | `venue_id` |
| `tbl_pitch_type_count` | Pitcher, team, season, game type, pitch type and count | `pitcher_id`, `team_id`, `season`, `game_type`, `pitch_type`, `balls`, `strikes` |
| `tbl_player_season` | Batter, season and game type | `batter_id`, `season`, `game_type` |
| `tbl_team_game` | Completed game and team | `game_pk`, `team_id` |
| `tbl_year_over_year` | Batter, season and game type | `batter_id`, `season`, `game_type` |
| `data_freshness` | One row in all | |

`pitch_key` is `game_pk-at_bat_number-pitch_number`, and `plate_appearance_key` is
`game_pk-at_bat_number`. Both facts are partitioned by `game_date`.

## Joins

| From | To | On |
| --- | --- | --- |
| Both facts | `dim_game` | `game_pk` |
| Both facts | `dim_player` | `batter_id`, `pitcher_id` or `catcher_id` = `player_id` |
| Both facts | `dim_team` | `batting_team_season_key` or `fielding_team_season_key` = `team_season_key` |
| `dim_game` | `dim_team` | `away_team_season_key` or `home_team_season_key` = `team_season_key` |
| `dim_game` | `dim_venue` | `venue_id` |
| Marts of players | `dim_player` | `batter_id` or `pitcher_id` = `player_id` |
| `tbl_pitch_type_count`, `tbl_team_game` | `dim_team` | `team_season_key` |

Join teams on the key, never on the abbreviation. `COL` is both Colorado and Colombia, and Savant
calls Oakland `ATH` in seasons when it was `OAK`.

## Rules

- **Filter on the game type.** The facts, `dim_game` and the marts hold all game types. `game_type =
  'R'` is the regular season, and the default of every metric.
- **Automatic balls and strikes are not pitches.** They are calls without a throw, such as an
  intentional walk or a pitch clock violation. They stay in `fct_pitches` with `is_automatic`, and
  no metric counts them as pitches.
- **A foul tip is a whiff,** as at Savant.
- **A batted ball needs both Savant columns to say so.** Savant also marks the last listed pitch of
  a few plate appearances as in play when it was not, mostly for batter interference.
- **A plate appearance that was cut short does not count.** A runner made the third out, or scored
  the winning run, before the batter finished.
- **At-bats follow the official scoring.** Reaching base on an illegal shift or on a fielder's
  interference is not an at-bat, although Savant calls both an error. A strikeout belongs to the
  batter who had two strikes.
- **Take runs and winners from `tbl_team_game` or `dim_game`.** They use MLB's final score.
  `runs_scored` in `fct_plate_appearances` misses runs that score between plate appearances, such as
  on a balk, or during one that was cut short.
- **Add up counts, not rates.** The marts keep the numerator and the denominator of each rate. A
  batter with two teams has one row in `tbl_player_season`. A pitcher with two teams has separate
  rows for each in `tbl_pitch_type_count`.
- **Year over year compares consecutive seasons.** After a missed season, the change is empty.

The two seeds, [`pitch_descriptions`](../seeds/pitch_descriptions.csv) and
[`plate_appearance_events`](../seeds/plate_appearance_events.csv), say what each Savant value counts
as. A value that is missing there fails the build, so that nothing drops out of a metric unnoticed.

## Metrics

[`metrics/catalog.yml`](../metrics/catalog.yml) is the source for the 12 metrics: definition,
formula, the columns to group by, and SQL for both the marts and the facts. Below the minimum
sample, show a value as uncertain or leave it out.

| Metric | Formula | Minimum sample |
| --- | --- | ---: |
| `pitch_count` | Pitches | 1 |
| `pitch_usage_rate` | Pitches of the type / pitches with a known type | 100 |
| `average_release_velocity` | Sum of release speeds / pitches with a measured speed | 50 |
| `strike_rate` | Strikes / pitches | 100 |
| `whiff_rate` | Whiffs / swings | 50 |
| `chase_rate` | Swings outside the zone / pitches outside the zone | 50 |
| `plate_appearances` | Plate appearances | 1 |
| `batting_average` | Hits / at-bats | 50 |
| `on_base_percentage` | (hits + walks + hit by pitches) / (at-bats + walks + hit by pitches + sacrifice flies) | 50 |
| `slugging_percentage` | Total bases / at-bats | 50 |
| `ops` | On-base percentage + slugging percentage | 50 |
| `hard_hit_rate` | Batted balls at 95 mph or more / batted balls with a measured exit velocity | 25 |

Do not compare `chase_rate` in 2026 with earlier seasons. MLB changed how it measures the strike
zone.

## Known gaps in the source

- **Do not use preseason games for pitch counts or pitch rates.** In 923 of the 2,589, nearly all
  from 2021 to 2024, Savant lists little more than the fewest pitches that fit each result, such as
  three strikes for a strikeout. 1,141 have no pitch speeds. Outside the preseason, every game has
  its real pitches, but two regular-season games, 632924 and 663023, have no speeds or pitch types.
- In three regular-season games and the 2025 All-Star Game, Savant's last score is one run short of
  the final score. They are named in [docs/rebuild.md](../docs/rebuild.md#reviewed-exceptions). The
  published scores are right.
