{#- The batting counts that every rate is made of, so that all marts count them the same way. -#}
{% macro batting_totals() -%}
    count(*) as plate_appearances,
    count(case when is_at_bat then 1 end) as at_bats,
    count(case when is_hit then 1 end) as hits,
    count(case when event = 'double' then 1 end) as doubles,
    count(case when event = 'triple' then 1 end) as triples,
    count(case when event = 'home_run' then 1 end) as home_runs,
    cast(sum(total_bases) as {{ dbt.type_bigint() }}) as total_bases,
    count(case when is_walk then 1 end) as walks,
    count(case when is_strikeout then 1 end) as strikeouts,
    count(case when is_hit_by_pitch then 1 end) as hit_by_pitches,
    count(case when is_sacrifice_fly then 1 end) as sacrifice_flies,
    count(case when is_batted_ball and launch_speed is not null then 1 end) as tracked_batted_balls,
    count(case when is_hard_hit then 1 end) as hard_hit_balls
{%- endmacro %}

{#- Rates for one row. For a longer period, add up the counts first and divide after that. -#}
{% macro batting_rates() -%}
    {%- set on_base = 'hits + walks + hit_by_pitches' -%}
    {%- set chances = 'at_bats + walks + hit_by_pitches + sacrifice_flies' -%}
    {{ rate('hits', 'at_bats') }} as batting_average,
    {{ rate(on_base, chances) }} as on_base_percentage,
    {{ rate('total_bases', 'at_bats') }} as slugging_percentage,
    {{ rate(on_base, chances) }} + {{ rate('total_bases', 'at_bats') }} as on_base_plus_slugging,
    {{ rate('hard_hit_balls', 'tracked_batted_balls') }} as hard_hit_rate
{%- endmacro %}
