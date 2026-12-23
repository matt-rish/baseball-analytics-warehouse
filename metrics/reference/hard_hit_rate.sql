select
    batter as entity,
    count(case when is_tracked and launch_speed >= 95 then 1 end)
        / nullif(count(case when is_tracked then 1 end), 0) as value,
    count(case when is_tracked then 1 end) as sample
from ({plate_appearances}) as p
group by 1
