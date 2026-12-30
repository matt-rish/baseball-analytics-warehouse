-- A pitch is a strike unless the batter took it outside the zone or was hit by it.
select
    pitcher as entity,
    1 - count(case when description in ('ball', 'blocked_ball', 'intent_ball', 'pitchout', 'hit_by_pitch') then 1 end)
        / count(*) as value,
    count(*) as sample
from baw_raw.statcast
where {where} and description not like 'automatic%'
group by 1
