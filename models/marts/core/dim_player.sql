select
    player_id,
    player_name,
    position_code,
    position_name,
    position_type,
    bats,
    throws
from {{ ref('stg_players') }}
