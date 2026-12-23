-- Savant and MLB date, group and classify a game the same way, suspended games included.
select p.game_pk, p.game_date, g.game_date as official_date, p.season, p.game_type
from {{ ref('fct_pitches') }} as p
inner join {{ ref('dim_game') }} as g on g.game_pk = p.game_pk
where p.game_date != g.game_date or p.season != g.season or p.game_type != g.game_type
group by all
