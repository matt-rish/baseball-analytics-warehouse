-- How has the mix of pitches changed over the seasons?
-- Metric: pitch_usage_rate, for seasons with its minimum of 100 pitches of a known type.
-- Types below 1% of a season are not listed, but they do count in the total.
with thrown as (
    select
        season,
        pitch_type,
        min(pitch_name) as pitch_name,
        sum(pitches) as pitches
    from {{ ref('tbl_pitch_type_count') }}
    where game_type = 'R'
        and pitch_type != 'UN'
    group by 1, 2
),

shares as (
    select
        *,
        sum(pitches) over (partition by season) as season_pitches
    from thrown
)

select
    season,
    pitch_type,
    pitch_name,
    pitches,
    round(100.0 * pitches / season_pitches, 1) as usage_percent
from shares
where season_pitches >= 100
    and pitches >= 0.01 * season_pitches
order by season, pitches desc, pitch_type
