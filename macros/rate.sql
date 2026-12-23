{#- A share or an average. Null when there is nothing to divide by. -#}
{% macro rate(numerator, denominator) -%}
    ({{ numerator }}) / nullif({{ denominator }}, 0)
{%- endmacro %}
