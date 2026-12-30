{#- Every pitch with the two teams, and what the pitch counts as. -#}
with pitches as (
    select
        p.*,
        case p.inning_half when 'Top' then g.away_team_id when 'Bot' then g.home_team_id end
            as batting_team_id,
        case p.inning_half when 'Top' then g.home_team_id when 'Bot' then g.away_team_id end
            as fielding_team_id,
        -- Both columns have to say so. Catcher's interference can be described as hit_into_play, and
        -- the last listed pitch can have an X without being put in play, mostly for batter interference.
        p.result_code = 'X' and p.description = 'hit_into_play' as is_batted_ball
    from {{ ref('stg_statcast') }} as p
    -- A pitch without its game would have no team, which the contracts of the facts refuse.
    left join {{ ref('stg_games') }} as g on g.game_pk = p.game_pk
)

select
    p.*,
    {{ team_season_key('p.batting_team_id', 'p.season') }} as batting_team_season_key,
    {{ team_season_key('p.fielding_team_id', 'p.season') }} as fielding_team_season_key,
    d.is_automatic,
    d.is_swing,
    d.is_whiff,
    d.is_strike,
    coalesce(p.zone > 9, false) as is_out_of_zone,
    p.is_batted_ball and coalesce(p.launch_speed >= 95, false) as is_hard_hit
from pitches as p
left join {{ ref('pitch_descriptions') }} as d on d.description = p.description
