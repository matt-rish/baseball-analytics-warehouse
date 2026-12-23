select
    venue_id,
    venue_name,
    city,
    state,
    country,
    latitude,
    longitude,
    time_zone,
    turf_type,
    roof_type,
    left_line_distance,
    left_center_distance,
    center_distance,
    right_center_distance,
    right_line_distance
from {{ ref('stg_venues') }}
