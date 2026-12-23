select
    batter as entity,
    sum(bases) / nullif(count(case when is_at_bat then 1 end), 0) as value,
    count(case when is_at_bat then 1 end) as sample
from ({plate_appearances}) as p
group by 1
