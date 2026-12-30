-- Whose pitch had the highest whiff rate in 2026?
-- Metric: whiff_rate. Its minimum is 50 swings. A ranking needs more, or luck fills the top.
select
    p.player_name as pitcher,
    t.pitch_type,
    min(t.pitch_name) as pitch_name,
    sum(t.swings) as swings,
    sum(t.whiffs) as whiffs,
    round(100.0 * sum(t.whiffs) / sum(t.swings), 1) as whiff_percent
from {{ ref('tbl_pitch_type_count') }} as t
inner join {{ ref('dim_player') }} as p on p.player_id = t.pitcher_id
where t.game_type = 'R'
    and t.season = 2026
    and t.pitch_type != 'UN'
group by t.pitcher_id, p.player_name, t.pitch_type
having sum(t.swings) >= 200
order by sum(t.whiffs) / sum(t.swings) desc, t.pitcher_id, t.pitch_type
limit 10
