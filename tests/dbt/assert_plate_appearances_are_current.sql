-- A build for a few dates leaves the others alone, so a change in their source, or in the rules that
-- classify them, must not go unnoticed.
{% set columns = [
    'plate_appearance_key', 'batter_id', 'pitcher_id', 'event', 'runs_scored', 'pitches_thrown', 'launch_speed',
    'expected_woba', 'is_at_bat', 'is_hit', 'is_walk', 'is_strikeout', 'is_hit_by_pitch', 'is_sacrifice_fly',
    'total_bases', 'is_batted_ball', 'is_hard_hit',
] | join(', ') %}

select {{ columns }} from {{ ref('int_plate_appearances') }}
except distinct
select {{ columns }} from {{ ref('fct_plate_appearances') }}
