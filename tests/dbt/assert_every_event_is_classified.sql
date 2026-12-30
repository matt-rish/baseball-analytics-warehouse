-- An event that the seed does not know would silently leave the plate appearances.
select p.event, count(*) as pitches
from {{ ref('int_pitch_flags') }} as p
left join {{ ref('plate_appearance_events') }} as e on e.event = p.event
where p.event is not null and e.event is null
group by p.event
