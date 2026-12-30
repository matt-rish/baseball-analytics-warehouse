-- How do pitchers change what they throw as the count changes? Fastballs here are four-seamers,
-- sinkers and cutters (FF, SI, FC). Chase rate is swings at pitches outside the zone. Automatic
-- balls and strikes are not pitches.

select
    balls,
    strikes,
    count(case when not is_automatic then 1 end) as pitches,
    count(case when not is_automatic and pitch_type in ('FF', 'SI', 'FC') then 1 end)
        / nullif(
            count(case when not is_automatic and pitch_type is not null and pitch_type != 'UN' then 1 end),
            0
        ) as fastball_share,
    avg(case when not is_automatic then release_speed end) as average_release_velocity,
    count(case when is_whiff then 1 end)
        / nullif(count(case when is_swing then 1 end), 0) as whiff_rate,
    count(case when is_out_of_zone and is_swing then 1 end)
        / nullif(count(case when is_out_of_zone and not is_automatic then 1 end), 0) as chase_rate
from {{ ref('fct_pitches') }}
where game_type = 'R'
group by 1, 2
order by 1, 2
