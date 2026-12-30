-- The fact has every plate appearance that ended with an official result, and no other.
with ended as (
    select distinct p.plate_appearance_key
    from {{ ref('fct_pitches') }} as p
    inner join {{ ref('plate_appearance_events') }} as e on e.event = p.event
    where e.is_plate_appearance
)

select coalesce(e.plate_appearance_key, f.plate_appearance_key) as plate_appearance_key
from ended as e
full outer join {{ ref('fct_plate_appearances') }} as f
    on f.plate_appearance_key = e.plate_appearance_key
where e.plate_appearance_key is null or f.plate_appearance_key is null
