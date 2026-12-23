-- A build for a few dates leaves the others alone, so a change in their source, or in the rules that
-- classify them, must not go unnoticed.
{% set columns = [
    'pitch_key', 'batter_id', 'pitcher_id', 'pitch_type', 'description', 'event', 'release_speed', 'zone',
    'launch_speed', 'expected_woba', 'is_automatic', 'is_swing', 'is_whiff', 'is_strike', 'is_out_of_zone',
    'is_batted_ball', 'is_hard_hit',
] | join(', ') %}

select {{ columns }} from {{ ref('int_pitch_flags') }}
except distinct
select {{ columns }} from {{ ref('fct_pitches') }}
