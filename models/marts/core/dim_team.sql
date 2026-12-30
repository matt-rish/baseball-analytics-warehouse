select
    team_season_key,
    team_id,
    season,
    team_name,
    abbreviation,
    location,
    -- The All-Star teams, 159 and 160, share the clubs' sport ID.
    coalesce(sport_id = 1, false) and team_id not in (159, 160) as is_mlb_club,
    league_name,
    division_name
from {{ ref('stg_teams') }}
