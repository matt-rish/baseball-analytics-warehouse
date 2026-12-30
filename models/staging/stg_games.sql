select
    game_pk,
    official_date as game_date,
    start_time,
    season,
    game_type,
    status_code,
    status,
    away_team_id,
    home_team_id,
    away_score,
    home_score,
    away_hits,
    home_hits,
    last_inning,
    venue_id
from {{ source('baw_raw', 'games') }}
