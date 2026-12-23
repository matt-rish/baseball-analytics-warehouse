-- The fact has exactly the pitches of the source, so its join to games drops and repeats nothing.
with counts as (
    select
        (select count(*) from {{ source('baw_raw', 'statcast') }}) as loaded,
        (select count(*) from {{ ref('fct_pitches') }}) as published
)

select loaded, published
from counts
where loaded != published
