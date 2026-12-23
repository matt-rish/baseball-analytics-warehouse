-- A pitch description that the seed does not know would silently leave the metrics.
select p.description, count(*) as pitches
from {{ ref('int_pitch_flags') }} as p
left join {{ ref('pitch_descriptions') }} as d on d.description = p.description
where d.description is null
group by p.description
