-- Every thrown pitch and every plate appearance is in each mart exactly once. The sum of an empty mart is
-- null, which `!=` would let through.
with facts as (
    select
        (select count(*) from {{ ref('fct_pitches') }} where not is_automatic) as pitches,
        (select count(*) from {{ ref('fct_plate_appearances') }}) as plate_appearances,
        (select sum(total_bases) from {{ ref('fct_plate_appearances') }}) as total_bases
),

marts as (
    select
        (select sum(pitches) from {{ ref('tbl_pitch_type_count') }}) as pitches,
        (select sum(plate_appearances) from {{ ref('tbl_player_season') }}) as season_plate_appearances,
        (select sum(plate_appearances) from {{ ref('tbl_team_game') }}) as game_plate_appearances,
        (select sum(total_bases) from {{ ref('tbl_player_season') }}) as season_total_bases,
        (select sum(total_bases) from {{ ref('tbl_team_game') }}) as game_total_bases,
        (select sum(plate_appearances) from {{ ref('tbl_year_over_year') }}) as compared_plate_appearances
)

select *
from facts
cross join marts
where marts.pitches is distinct from facts.pitches
    or season_plate_appearances is distinct from facts.plate_appearances
    or game_plate_appearances is distinct from facts.plate_appearances
    or compared_plate_appearances is distinct from facts.plate_appearances
    or season_total_bases is distinct from facts.total_bases
    or game_total_bases is distinct from facts.total_bases
