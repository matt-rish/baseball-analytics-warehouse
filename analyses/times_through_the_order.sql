-- Do pitchers lose stuff and miss fewer bats the second and third time through the order?
-- Regular season only. Times through the order comes from Savant, this plate appearance included.
-- A fourth time is rare and is left out. Rates add up the pitches or swings in that pass.

with pitches as (
    select *
    from {{ ref('fct_pitches') }}
    where game_type = 'R' and times_through_order between 1 and 3
),

last_pitch as (
    select plate_appearance_key, times_through_order
    from pitches
    qualify row_number() over (partition by plate_appearance_key order by pitch_number desc) = 1
),

pitching as (
    select
        times_through_order,
        count(case when not is_automatic then 1 end) as pitches,
        count(distinct pitcher_id) as pitchers,
        avg(case when not is_automatic then release_speed end) as average_release_velocity,
        count(case when is_whiff then 1 end)
            / nullif(count(case when is_swing then 1 end), 0) as whiff_rate,
        count(case when is_strike and not is_automatic then 1 end)
            / nullif(count(case when not is_automatic then 1 end), 0) as strike_rate,
        count(case when is_hard_hit then 1 end)
            / nullif(count(case when is_batted_ball and launch_speed is not null then 1 end), 0)
            as hard_hit_rate
    from pitches
    group by 1
),

batting as (
    select
        p.times_through_order,
        count(*) as plate_appearances,
        count(case when a.is_hit then 1 end)
            / nullif(count(case when a.is_at_bat then 1 end), 0) as batting_average,
        count(case when a.is_hit or a.is_walk or a.is_hit_by_pitch then 1 end)
            / nullif(
                count(case when a.is_at_bat or a.is_walk or a.is_hit_by_pitch or a.is_sacrifice_fly then 1 end),
                0
            )
            + sum(a.total_bases) / nullif(count(case when a.is_at_bat then 1 end), 0)
            as on_base_plus_slugging,
        count(case when a.is_strikeout then 1 end) / count(*) as strikeout_rate
    from {{ ref('fct_plate_appearances') }} as a
    inner join last_pitch as p on p.plate_appearance_key = a.plate_appearance_key
    where a.game_type = 'R'
    group by 1
)

select
    pitching.times_through_order,
    pitching.pitches,
    pitching.pitchers,
    pitching.average_release_velocity,
    pitching.whiff_rate,
    pitching.strike_rate,
    pitching.hard_hit_rate,
    batting.plate_appearances,
    batting.batting_average,
    batting.on_base_plus_slugging,
    batting.strikeout_rate
from pitching
inner join batting on batting.times_through_order = pitching.times_through_order
order by pitching.times_through_order
