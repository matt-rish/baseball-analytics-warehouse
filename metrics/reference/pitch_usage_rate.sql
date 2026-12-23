with known as (
    select pitcher, pitch_type
    from baw_raw.statcast
    where {where} and description not like 'automatic%' and coalesce(pitch_type, 'UN') != 'UN'
),

totals as (
    select pitcher, count(*) as pitches
    from known
    group by 1
)

select k.pitcher as entity, k.pitch_type as split, count(*) / max(t.pitches) as value, max(t.pitches) as sample
from known as k
inner join totals as t on t.pitcher = k.pitcher
group by 1, 2
