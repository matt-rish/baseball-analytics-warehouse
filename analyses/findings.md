# Findings from the 2026 regular season

These notes come from the five analyses in this folder, run on a local warehouse of 2026 games
from 25 March through 28 October. The regular season in that range is 2,429 games, 714,483 thrown
pitches and 183,849 plate appearances. All 48 metric checks passed on this warehouse, including
the frozen numbers of 1 April.

The warehouse holds only 2026 here, so these are one-season results. Chase rate should not be
compared with earlier seasons: the strike zone is measured differently from 2026 on.

## Times through the order

Pitchers were worse the second and third time through the order. Strike rate barely moved.

| Time through | Pitches | Velocity (mph) | Whiff rate | Hard-hit rate | OPS | Strikeout rate |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| First | 460,827 | 89.97 | 25.9% | 38.0% | .706 | 23.3% |
| Second | 170,683 | 89.04 | 23.7% | 39.1% | .739 | 20.4% |
| Third | 81,378 | 88.93 | 23.2% | 41.5% | .747 | 19.5% |

Average release velocity fell by about 1 mph from the first pass to the third. Whiff rate fell by
2.8 percentage points, and hard-hit rate rose by 3.5 points. Strikeout rate fell from 23.3% to
19.5%. OPS rose on each later pass.

The third pass is a selected sample: 282 pitchers reached it, against 868 on the first. Those are
mostly starters who were still in the game.

## Platoon splits

Batters facing the opposite hand had a .738 OPS. Batters facing the same hand had .692, a gap of
46 points. Walk rate was 9.7% against the opposite hand and 7.8% against the same hand.

The weakest matchup was left-handed batters against left-handed pitchers: 18,862 plate
appearances, .237 average, .676 OPS and a 34.9% hard-hit rate. Left-handed batters against
right-handed pitchers were the strongest: .743 OPS and a 40.1% hard-hit rate.

## Count leverage

Pitchers threw far more fastballs when they were behind, and batters chased more with two strikes.
Fastballs here are four-seamers, sinkers and cutters.

| Count | Pitches | Fastball share | Velocity (mph) | Chase rate |
| --- | ---: | ---: | ---: | ---: |
| 0-0 | 183,681 | 60.0% | 89.56 | 17.7% |
| 0-2 | 48,561 | 42.6% | 89.05 | 35.9% |
| 3-0 | 7,652 | 94.3% | 93.03 | 2.8% |
| 3-2 | 35,929 | 63.2% | 90.80 | 45.7% |

On 3-0, chase rate was almost zero: batters took unless the pitch was a strike. On 3-2, chase rate
was the highest of any count.

## Home field

Home teams won 52.9% of games and had a .730 OPS, against .708 for away teams. Hard-hit rate was
almost the same: 38.8% at home and 38.7% on the road. The home edge showed up in results and run
scoring more than in contact quality. Home teams also bat last, which can change the last innings.

## Hard-hit rate and results

Among 534 batters with at least 50 plate appearances, hard-hit rate correlated only 0.16 with
batting average and 0.46 with OPS. Splitting those batters into three equal groups by hard-hit
rate still separated OPS:

| Hard-hit group | Batters | Hard-hit rate | Average | OPS |
| --- | ---: | ---: | ---: | ---: |
| Lowest | 178 | 28.4% | .231 | .639 |
| Middle | 178 | 38.1% | .229 | .671 |
| Highest | 178 | 46.5% | .245 | .753 |

Batting average was slightly lower in the middle group than in the lowest one. OPS still rose.
Hard contact was a clearer hitter signal than batting average.

## What to do next

- Repeat these queries on the full 2021–2026 snapshot, and keep 2026 chase rate apart from earlier
  seasons.
- Compare hard-hit rate with expected wOBA, which the pitch and plate-appearance facts already
  store.
- Add year-over-year change for pitchers, not only for batters.
