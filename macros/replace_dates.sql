{#-
    A fact is rebuilt one range of game dates at a time.

    The first build, and one with --full-refresh, covers every date. Any other build needs the dates
    to replace:

        dbt build --vars '{start_date: 2026-04-01, end_date: 2026-04-30}'

    Every date in the range is replaced, even one that has no rows any more.
-#}

{% macro replace_dates_strategy() -%}
    {{ return('insert_overwrite' if target.type == 'bigquery' else 'replace_dates') }}
{%- endmacro %}

{#- Every date in the range as a SQL literal, or none when no range was given. -#}
{% macro dates_to_replace() -%}
    {%- set start_date, end_date = var('start_date', none), var('end_date', none) -%}
    {%- if not start_date or not end_date -%}
        {{ return(none) }}
    {%- endif -%}
    {%- set first = modules.datetime.datetime.strptime(start_date | string, '%Y-%m-%d') -%}
    {%- set last = modules.datetime.datetime.strptime(end_date | string, '%Y-%m-%d') -%}
    {%- if first > last -%}
        {{ exceptions.raise_compiler_error("start_date " ~ start_date ~ " is after end_date " ~ end_date) }}
    {%- endif -%}
    {%- set dates = [] -%}
    {%- for day in range((last - first).days + 1) -%}
        {%- do dates.append("date '" ~ (first + modules.datetime.timedelta(days=day)).strftime('%Y-%m-%d') ~ "'") -%}
    {%- endfor -%}
    {{ return(dates) }}
{%- endmacro %}

{% macro where_dates_are_wanted() -%}
    {#- Compiling and generating docs change nothing, so they need no dates. -#}
    {%- if is_incremental() and flags.WHICH not in ('compile', 'generate') -%}
        {%- set dates = dates_to_replace() -%}
        {%- if not dates -%}
            {{ exceptions.raise_compiler_error(
                "Give the dates to replace with --vars '{start_date: 2026-04-01, end_date: 2026-04-30}', "
                "or rebuild everything with --full-refresh."
            ) }}
        {%- endif -%}
        where game_date between {{ dates | first }} and {{ dates | last }}
    {%- endif -%}
{%- endmacro %}

{#- DuckDB has no insert_overwrite, so this does the same as BigQuery's. dbt finds it by its name. -#}
{% macro get_incremental_replace_dates_sql(arg_dict) -%}
    {%- set columns = get_quoted_csv(arg_dict['dest_columns'] | map(attribute='name')) -%}
    delete from {{ arg_dict['target_relation'] }} {{ where_dates_are_wanted() }};
    insert into {{ arg_dict['target_relation'] }} ({{ columns }})
    select {{ columns }} from {{ arg_dict['temp_relation'] }}
{%- endmacro %}
