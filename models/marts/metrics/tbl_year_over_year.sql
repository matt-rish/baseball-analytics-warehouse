{% set metrics = [
    'batting_average', 'on_base_percentage', 'slugging_percentage', 'on_base_plus_slugging', 'hard_hit_rate',
] %}

-- The season before is the one a year earlier. A batter who missed it has nothing to compare with.
select
    this_season.batter_id,
    this_season.season,
    this_season.game_type,
    this_season.plate_appearances,
    last_season.plate_appearances as previous_plate_appearances
    {%- for metric in metrics %},
    this_season.{{ metric }},
    last_season.{{ metric }} as previous_{{ metric }},
    this_season.{{ metric }} - last_season.{{ metric }} as {{ metric }}_change
    {%- endfor %}
from {{ ref('tbl_player_season') }} as this_season
left join {{ ref('tbl_player_season') }} as last_season
    on last_season.batter_id = this_season.batter_id
    and last_season.game_type = this_season.game_type
    and last_season.season = this_season.season - 1
