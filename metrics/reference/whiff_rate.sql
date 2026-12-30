-- The batter swung unless the pitch was taken. The swing missed unless it was a foul or put in play.
with swings as (
    select pitcher, description in ('foul', 'foul_bunt', 'foul_pitchout', 'hit_into_play') as is_contact
    from baw_raw.statcast
    where {where}
        and description not like 'automatic%'
        and description not in ('ball', 'blocked_ball', 'intent_ball', 'pitchout', 'hit_by_pitch', 'called_strike')
)

select pitcher as entity, 1 - count(case when is_contact then 1 end) / count(*) as value, count(*) as sample
from swings
group by 1
