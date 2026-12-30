-- Zones 11 to 14 surround the strike zone. The batter chased unless the pitch was taken.
with outside as (
    select
        pitcher,
        description in ('ball', 'blocked_ball', 'intent_ball', 'pitchout', 'hit_by_pitch', 'called_strike') as is_taken
    from baw_raw.statcast
    where {where} and description not like 'automatic%' and zone in (11, 12, 13, 14)
)

select pitcher as entity, 1 - count(case when is_taken then 1 end) / count(*) as value, count(*) as sample
from outside
group by 1
