{#- One row per official plate appearance, taken from its last pitch. -#}
with pitches as (
    select
        *,
        row_number() over in_order as from_last,
        count(case when not is_automatic then 1 end) over whole as pitches_thrown,
        min(batting_score) over whole as batting_score_before,
        first_value(case when strikes = 1 then batter_id end) over strike_two_first as strike_two_batter_id,
        first_value(case when strikes = 1 then batter_side end) over strike_two_first as strike_two_batter_side
    from {{ ref('int_pitch_flags') }}
    window
        -- The date is here so that a build for a few dates reads only those dates.
        whole as (partition by game_date, plate_appearance_key),
        in_order as (whole order by pitch_number desc),
        -- The last pitch at one strike is the one that made it two.
        strike_two_first as (whole order by case when strikes = 1 then pitch_number end desc nulls last)
)

select
    p.plate_appearance_key,
    p.game_pk,
    p.at_bat_number,
    p.game_date,
    p.season,
    p.game_type,
    -- A strikeout belongs to the batter who had two strikes, even if a pinch hitter finished it.
    case when e.is_strikeout then coalesce(p.strike_two_batter_id, p.batter_id) else p.batter_id end as batter_id,
    p.pitcher_id,
    p.catcher_id,
    p.batting_team_id,
    p.fielding_team_id,
    p.batting_team_season_key,
    p.fielding_team_season_key,
    case when e.is_strikeout then coalesce(p.strike_two_batter_side, p.batter_side) else p.batter_side end
        as batter_side,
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
    -- Savant calls it an error when an illegal shift or a fielder's interference puts the batter on
    -- base. Neither is an at-bat.
    e.is_at_bat
        and not (
            p.event = 'field_error'
            and (
                coalesce(p.play_description, '') like '%shift violation error%'
                or coalesce(p.play_description, '') like '%reaches on an interference error%'
            )
        ) as is_at_bat,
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
