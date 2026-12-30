{#- The key of dim_team, for a team and season in any other table. -#}
{% macro team_season_key(team_id, season) -%}
    concat(cast({{ team_id }} as string), '-', cast({{ season }} as string))
{%- endmacro %}
