-- Does hard contact show up in results more clearly than batting average? Batters need 50 plate
-- appearances.
-- The first result is the correlation of hard-hit rate with batting average and with OPS. The
-- second splits those batters into three groups by hard-hit rate.

with qualified as (
    select *
    from {{ ref('tbl_player_season') }}
    where game_type = 'R' and plate_appearances >= 50 and hard_hit_rate is not null
),

correlation as (
    select
        'correlation' as section,
        cast(null as {{ dbt.type_int() }}) as tercile,
        count(*) as batters,
        corr(hard_hit_rate, batting_average) as hard_hit_batting_average,
        corr(hard_hit_rate, on_base_plus_slugging) as hard_hit_ops,
        avg(hard_hit_rate) as hard_hit_rate,
        avg(batting_average) as batting_average,
        avg(on_base_plus_slugging) as on_base_plus_slugging
    from qualified
),

terciles as (
    select
        'tercile' as section,
        ntile(3) over (order by hard_hit_rate) as tercile,
        hard_hit_rate,
        batting_average,
        on_base_plus_slugging
    from qualified
)

select * from correlation
union all
select
    section,
    tercile,
    count(*) as batters,
    cast(null as {{ 'float64' if target.type == 'bigquery' else 'double' }}) as hard_hit_batting_average,
    cast(null as {{ 'float64' if target.type == 'bigquery' else 'double' }}) as hard_hit_ops,
    avg(hard_hit_rate) as hard_hit_rate,
    avg(batting_average) as batting_average,
    avg(on_base_plus_slugging) as on_base_plus_slugging
from terciles
group by section, tercile
order by section, tercile
