# Example analyses

Five questions answered with the published marts in `baw_analytics`. Each one uses a metric from the
[catalog](../metrics/catalog.yml), covers the regular season only, and leaves out samples below the
minimum of that metric. The findings were read from production on 2026-12-30, after the end of the
2026 season.

To run one, give its name:

```bash
uv run --env-file .env dbt show --profiles-dir profiles --target prod --select whiff_rate --limit -1
```

`--limit -1` shows every row. Without it, dbt adds a limit of its own, which fails on the queries
that already have one.

## Pitch usage

[pitch_usage.sql](pitch_usage.sql): How has the mix of pitches changed over the seasons?

**The sweeper grew the most, while the four-seam fastball and the slider lost ground.** The sweeper
went from 2.4% of all pitches in 2021 to 8.3% in 2026. The four-seam fastball fell from 35.5% to
30.7%, but is still the most common pitch. The split-finger doubled from a small base.

| Share of pitches | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 4-Seam Fastball | 35.5% | 33.2% | 32.1% | 31.9% | 31.9% | 30.7% |
| Sinker | 15.2% | 15.4% | 15.5% | 15.8% | 15.5% | 16.6% |
| Slider | 16.6% | 16.3% | 15.6% | 14.7% | 14.4% | 13.1% |
| Sweeper | 2.4% | 4.5% | 6.5% | 7.4% | 7.7% | 8.3% |
| Split-Finger | 1.6% | 1.6% | 2.2% | 3.1% | 3.3% | 3.2% |

The pitch types are Savant's labels. Where a slider ends and a sweeper begins is their choice.

## Average release velocity

[release_velocity.sql](release_velocity.sql): Is the four-seam fastball still getting faster?

**Yes, in every season.** The average rose from 93.7 mph in 2021 to 94.8 mph in 2026. The number of
pitchers who average 97 mph or more went from 35 to 80, out of about 600 each season.

| Season | Pitchers | Average mph | Pitchers at 97 mph or more |
| --- | ---: | ---: | ---: |
| 2021 | 607 | 93.71 | 35 |
| 2022 | 587 | 93.93 | 40 |
| 2023 | 580 | 94.17 | 46 |
| 2024 | 573 | 94.31 | 58 |
| 2025 | 597 | 94.51 | 76 |
| 2026 | 597 | 94.80 | 80 |

A pitcher counts with at least 50 measured four-seam fastballs in the season.

## Whiff rate

[whiff_rate.sql](whiff_rate.sql): Whose pitch had the highest whiff rate in 2026?

**Mason Miller's slider: batters missed it on 56.3% of their swings.** Half of the ten pitches that
the query lists are sliders, and none is a fastball. The first five:

| Pitcher | Pitch | Swings | Whiff rate |
| --- | --- | ---: | ---: |
| Mason Miller | Slider | 247 | 56.3% |
| Fernando Cruz | Split-Finger | 244 | 52.0% |
| Chase Burns | Slider | 509 | 51.9% |
| Jeff Hoffman | Slider | 261 | 51.0% |
| Andrés Muñoz | Slider | 218 | 49.5% |

The catalog asks for 50 swings. This ranking asks for 200, because luck decides the top of a list of
small samples. Foul tips count as whiffs, as they do at Savant.

## Batting season line

[batting_season_line.sql](batting_season_line.sql): Who had the best batting lines of 2026?

**Yordan Alvarez, by a wide margin.** His OPS of 1.033 was .090 ahead of the next batter, Pete
Crow-Armstrong. Of the ten batters that the query lists, Crow-Armstrong hit the most home runs, 45,
and James Wood hit the ball hard most often: 59.1% of his measured batted balls left the bat at 95
mph or more. The first five:

| Batter | Plate appearances | Home runs | Average | On-base | Slugging | OPS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Yordan Alvarez | 692 | 42 | .316 | .432 | .601 | 1.033 |
| Pete Crow-Armstrong | 726 | 45 | .280 | .372 | .570 | .943 |
| Willson Contreras | 535 | 27 | .275 | .386 | .516 | .901 |
| Ben Rice | 667 | 41 | .264 | .363 | .534 | .897 |
| James Wood | 623 | 30 | .265 | .388 | .503 | .891 |

The list asks for 502 plate appearances, as MLB does for its leaders. OPS adds the exact rates, so
it can differ by .001 from the sum of the two rounded ones, which is what MLB shows.

## Year-over-year OPS

[year_over_year_ops.sql](year_over_year_ops.sql): Whose OPS changed the most from 2025 to 2026?

**Jordan Walker gained the most, and Cal Raleigh lost the most.** Of the 194 batters with at least
300 plate appearances in both seasons, these moved furthest:

| Batter | 2025 | 2026 | Change |
| --- | ---: | ---: | ---: |
| Jordan Walker | .584 | .793 | +.210 |
| Joc Pederson | .614 | .816 | +.203 |
| Ty France | .681 | .865 | +.184 |
| Zach McKinstry | .771 | .582 | -.189 |
| George Springer | .959 | .726 | -.233 |
| Cal Raleigh | .948 | .664 | -.283 |

The changes are rounded from the exact values. A very good or very bad season is often followed by a
more ordinary one, so a large change is not proof of a new level.
