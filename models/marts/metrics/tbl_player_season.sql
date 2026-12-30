with totals as (
    select
        batter_id,
        season,
        game_type,
        count(distinct batting_team_id) as team_count,
        count(distinct game_pk) as games_batted,
        {{ batting_totals() }}
    from {{ ref('fct_plate_appearances') }}
    group by 1, 2, 3
)

select
    totals.*,
    {{ batting_rates() }}
from totals
