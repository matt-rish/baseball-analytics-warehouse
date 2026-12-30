-- Who had the best batting lines of 2026?
-- Metrics: batting_average, on_base_percentage, slugging_percentage, ops and hard_hit_rate.
-- Their minimum is 50 at-bats, and 25 measured batted balls. A ranking uses MLB's own rule for its
-- leaders instead: 502 plate appearances.
select
    p.player_name as batter,
    b.team_count,
    b.plate_appearances,
    b.home_runs,
    round(b.batting_average, 3) as batting_average,
    round(b.on_base_percentage, 3) as on_base_percentage,
    round(b.slugging_percentage, 3) as slugging_percentage,
    round(b.on_base_plus_slugging, 3) as ops,
    round(100 * b.hard_hit_rate, 1) as hard_hit_percent
from {{ ref('tbl_player_season') }} as b
inner join {{ ref('dim_player') }} as p on p.player_id = b.batter_id
where b.game_type = 'R'
    and b.season = 2026
    and b.plate_appearances >= 502
order by b.on_base_plus_slugging desc, b.batter_id
limit 10
