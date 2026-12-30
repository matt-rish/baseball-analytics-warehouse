-- Do home teams hit and win more? Each completed regular-season game contributes one home row and
-- one away row. Hard-hit rate is of tracked batted balls. The home team bats last, so a late lead
-- can change how the last innings are played.

select
    is_home,
    count(*) as team_games,
    avg(runs) as runs_per_game,
    sum(hits) / nullif(sum(at_bats), 0) as batting_average,
    sum(hits + walks + hit_by_pitches)
        / nullif(sum(at_bats + walks + hit_by_pitches + sacrifice_flies), 0)
        + sum(total_bases) / nullif(sum(at_bats), 0) as on_base_plus_slugging,
    sum(hard_hit_balls) / nullif(sum(tracked_batted_balls), 0) as hard_hit_rate,
    avg(case when is_win then 1.0 else 0.0 end) as win_rate
from {{ ref('tbl_team_game') }}
where game_type = 'R'
group by 1
order by 1
