select
    game_pk,
    game_date,
    start_time,
    season,
    game_type,
    case game_type
        when 'E' then 'Exhibition'
        when 'S' then 'Spring training'
        when 'R' then 'Regular season'
        when 'A' then 'All-Star Game'
        when 'F' then 'Wild card'
        when 'D' then 'Division series'
        when 'L' then 'League championship'
        when 'W' then 'World Series'
        else 'Other'
    end as game_type_name,
    status_code = 'F' as is_completed,
    status,
    away_team_id,
    home_team_id,
    {{ team_season_key('away_team_id', 'season') }} as away_team_season_key,
    {{ team_season_key('home_team_id', 'season') }} as home_team_season_key,
    away_score,
    home_score,
    away_hits,
    home_hits,
    case
        when status_code = 'F' and away_score > home_score then away_team_id
        when status_code = 'F' and home_score > away_score then home_team_id
    end as winning_team_id,
    last_inning,
    venue_id
from {{ ref('stg_games') }}
