select pitcher as entity, sum(release_speed) / nullif(count(release_speed), 0) as value, count(release_speed) as sample
from baw_raw.statcast
where {where} and description not like 'automatic%'
group by 1
