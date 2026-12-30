-- Whose OPS changed the most from 2025 to 2026?
-- Metric: ops. Its minimum is 50 at-bats. Two seasons are compared here, so both need 300 plate
-- appearances. Batters who missed 2025 have no change and are left out.
with changes as (
    select
        p.player_name as batter,
        y.previous_plate_appearances,
        y.plate_appearances,
        y.previous_on_base_plus_slugging as previous_ops,
        y.on_base_plus_slugging as ops,
        y.on_base_plus_slugging_change as ops_change,
        row_number() over (order by y.on_base_plus_slugging_change desc, y.batter_id) as gain_rank,
        row_number() over (order by y.on_base_plus_slugging_change, y.batter_id) as loss_rank,
        count(*) over () as batters
    from {{ ref('tbl_year_over_year') }} as y
    inner join {{ ref('dim_player') }} as p on p.player_id = y.batter_id
    where y.game_type = 'R'
        and y.season = 2026
        and y.plate_appearances >= 300
        and y.previous_plate_appearances >= 300
)

select
    batter,
    previous_plate_appearances,
    plate_appearances,
    round(previous_ops, 3) as previous_ops,
    round(ops, 3) as ops,
    round(ops_change, 3) as ops_change,
    batters
from changes
where gain_rank <= 5
    or loss_rank <= 5
order by ops_change desc, batter
