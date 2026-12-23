{#- One row per official plate appearance, taken from its last pitch. -#}
with pitches as (
    select
        *,
        row_number() over in_order as from_last,
        count(case when not is_automatic then 1 end) over whole as pitches_thrown,
        min(batting_score) over whole as batting_score_before
    from {{ ref('int_pitch_flags') }}
    window
        -- The date is here so that a build for a few dates reads only those dates.
        whole as (partition by game_date, plate_appearance_key),
        in_order as (whole order by pitch_number desc)
)

select
    p.plate_appearance_key,
    p.game_pk,
    p.at_bat_number,
    p.game_date,
    p.season,
    p.game_type,
    p.batter_id,
    p.pitcher_id,
    p.catcher_id,
    p.batting_team_id,
    p.fielding_team_id,
    p.batting_team_season_key,
    p.fielding_team_season_key,
    p.batter_side,
    p.pitcher_hand,
    p.inning,
    p.inning_half,
    p.outs,
    p.batting_score_before as batting_score,
    p.fielding_score,
    p.batting_score_after - p.batting_score_before as runs_scored,
    p.pitches_thrown,
    p.event,
    p.play_description,
    e.is_at_bat,
    e.is_hit,
    e.is_walk,
    e.is_strikeout,
    e.is_hit_by_pitch,
    e.is_sacrifice_fly,
    e.total_bases,
    p.is_batted_ball,
    p.is_hard_hit,
    p.batted_ball_type,
    p.launch_speed,
    p.launch_angle,
    p.expected_batting_average,
    p.expected_woba,
    p.expected_slugging,
    p.woba_value,
    p.woba_denominator
from pitches as p
inner join {{ ref('plate_appearance_events') }} as e on e.event = p.event
where p.from_last = 1 and e.is_plate_appearance
