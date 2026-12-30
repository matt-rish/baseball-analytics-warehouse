-- MLB's own hit totals, for finished games that count.
with hits as (
    select
        game_pk,
        sum(case when inning_half = 'Top' and is_hit then 1 else 0 end) as away_hits,
        sum(case when inning_half = 'Bot' and is_hit then 1 else 0 end) as home_hits
    from {{ ref('fct_plate_appearances') }}
    group by game_pk
)

select g.game_pk, h.away_hits, g.away_hits as official_away, h.home_hits, g.home_hits as official_home
from {{ ref('dim_game') }} as g
left join hits as h on h.game_pk = g.game_pk
where
    g.is_completed
    and g.game_type not in ('E', 'S')
    and (coalesce(h.away_hits, -1) != g.away_hits or coalesce(h.home_hits, -1) != g.home_hits)
