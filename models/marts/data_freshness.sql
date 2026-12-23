-- One row that says how far the published data reaches.
select
    min(game_date) as first_date,
    max(game_date) as through_date,
    date '{{ var("snapshot_through_date") }}' as expected_through_date,
    max(game_date) >= date '{{ var("snapshot_through_date") }}' as reaches_last_date,
    count(distinct season) as seasons,
    count(distinct game_pk) as games,
    count(*) as pitch_rows
from {{ ref('fct_pitches') }}
