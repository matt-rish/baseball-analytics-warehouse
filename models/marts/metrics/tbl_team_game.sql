with team_games as (
    select
        game_pk,
        game_date,
        season,
        game_type,
        home_team_id as team_id,
        home_team_season_key as team_season_key,
        away_team_id as opponent_team_id,
        true as is_home,
        home_score as runs,
        away_score as runs_allowed,
        coalesce(winning_team_id = home_team_id, false) as is_win
    from {{ ref('dim_game') }}
    where is_completed

    union all

    select
        game_pk,
        game_date,
        season,
        game_type,
        away_team_id as team_id,
        away_team_season_key as team_season_key,
        home_team_id as opponent_team_id,
        false as is_home,
        away_score as runs,
        home_score as runs_allowed,
        coalesce(winning_team_id = away_team_id, false) as is_win
    from {{ ref('dim_game') }}
    where is_completed
),

totals as (
    select
        game_pk,
        batting_team_id as team_id,
        {{ batting_totals() }}
    from {{ ref('fct_plate_appearances') }}
    group by 1, 2
),

batting as (
    select
        g.*,
        t.plate_appearances,
        t.at_bats,
        t.hits,
        t.doubles,
        t.triples,
        t.home_runs,
        t.total_bases,
        t.walks,
        t.strikeouts,
        t.hit_by_pitches,
        t.sacrifice_flies,
        t.tracked_batted_balls,
        t.hard_hit_balls
    from team_games as g
    inner join totals as t on t.game_pk = g.game_pk and t.team_id = g.team_id
)

select
    batting.*,
    {{ batting_rates() }}
from batting
