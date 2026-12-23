select
    batter as entity,
    count(case when bases > 0 then 1 end) / nullif(count(case when is_at_bat then 1 end), 0) as value,
    count(case when is_at_bat then 1 end) as sample
from ({plate_appearances}) as p
group by 1
