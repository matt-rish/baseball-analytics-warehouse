-- Savant uses 1 to 9 inside the strike zone and 11 to 14 outside. Zone 10 is unused.
select pitch_key, zone
from {{ ref('fct_pitches') }}
where zone is not null and zone not in (1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 13, 14)
