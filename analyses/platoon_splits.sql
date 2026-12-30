-- How large is the platoon advantage? Same-side means a left-handed batter facing a left-handed
-- pitcher, or a right-handed batter facing a right-handed pitcher. Switch hitters are stored as the
-- side they actually batted from.

select
    case when batter_side = pitcher_hand then 'same' else 'opposite' end as platoon,
    batter_side,
    pitcher_hand,
    count(*) as plate_appearances,
    count(case when is_hit then 1 end)
        / nullif(count(case when is_at_bat then 1 end), 0) as batting_average,
    count(case when is_hit or is_walk or is_hit_by_pitch then 1 end)
        / nullif(
            count(case when is_at_bat or is_walk or is_hit_by_pitch or is_sacrifice_fly then 1 end),
            0
        )
        + sum(total_bases) / nullif(count(case when is_at_bat then 1 end), 0)
        as on_base_plus_slugging,
    count(case when is_strikeout then 1 end) / count(*) as strikeout_rate,
    count(case when is_walk then 1 end) / count(*) as walk_rate,
    count(case when is_hard_hit then 1 end)
        / nullif(count(case when is_batted_ball and launch_speed is not null then 1 end), 0)
        as hard_hit_rate
from {{ ref('fct_plate_appearances') }}
where game_type = 'R'
group by 1, 2, 3
order by 1, 2, 3
