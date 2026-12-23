-- Automatic calls are the only rows without a pitch.
select pitcher as entity, count(*) as value, count(*) as sample
from baw_raw.statcast
where {where} and description not like 'automatic%'
group by 1
