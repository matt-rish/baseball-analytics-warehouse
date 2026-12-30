select batter as entity, count(*) as value, count(*) as sample
from ({plate_appearances}) as p
group by 1
