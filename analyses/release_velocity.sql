-- Is the four-seam fastball still getting faster?
-- Metric: average_release_velocity. A pitcher counts with at least 50 measured pitches.
with pitchers as (
    select
        t.season,
        t.pitcher_id,
        sum(t.release_speed_total) as release_speed_total,
        sum(t.tracked_pitches) as tracked_pitches
    from {{ ref('tbl_pitch_type_count') }} as t
    where t.game_type = 'R'
        and t.pitch_type = 'FF'
    group by 1, 2
    having sum(t.tracked_pitches) >= 50
)

select
    p.season,
    count(*) as pitchers,
    sum(p.tracked_pitches) as tracked_pitches,
    round(sum(p.release_speed_total) / sum(p.tracked_pitches), 2) as average_mph,
    count(case when p.release_speed_total / p.tracked_pitches >= 97 then 1 end)
        as pitchers_at_97_mph,
    round(max(p.release_speed_total / p.tracked_pitches), 1) as fastest_pitcher_mph
from pitchers as p
group by 1
order by p.season
