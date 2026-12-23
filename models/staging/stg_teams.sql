select
    {{ team_season_key('team_id', 'season') }} as team_season_key,
    team_id,
    season,
    name as team_name,
    abbreviation,
    location_name as location,
    sport_id,
    league_name,
    division_name
from {{ source('baw_raw', 'teams') }}
