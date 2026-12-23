-- Sacrifice bunts and interference are plate appearances that do not count here.
select
    batter as entity,
    count(case when bases > 0 or is_free_base then 1 end)
        / nullif(count(case when is_at_bat or is_free_base or is_sacrifice_fly then 1 end), 0) as value,
    count(case when is_at_bat or is_free_base or is_sacrifice_fly then 1 end) as sample
from ({plate_appearances}) as p
group by 1
