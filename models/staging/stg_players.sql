select
    player_id,
    full_name as player_name,
    primary_position_code as position_code,
    primary_position_name as position_name,
    primary_position_type as position_type,
    bat_side_code as bats,
    pitch_hand_code as throws
from {{ source('baw_raw', 'players') }}
