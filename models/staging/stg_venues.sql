select
    venue_id,
    name as venue_name,
    city,
    state,
    country,
    latitude,
    longitude,
    time_zone_id as time_zone,
    turf_type,
    roof_type,
    left_line as left_line_distance,
    left_center as left_center_distance,
    center as center_distance,
    right_center as right_center_distance,
    right_line as right_line_distance
from {{ source('baw_raw', 'venues') }}
