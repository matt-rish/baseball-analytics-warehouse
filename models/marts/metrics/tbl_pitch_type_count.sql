select
    pitcher_id,
    fielding_team_id as team_id,
    season,
    game_type,
    coalesce(pitch_type, 'UN') as pitch_type,
    balls,
    strikes,
    fielding_team_season_key as team_season_key,
    coalesce(max(pitch_name), 'Unknown') as pitch_name,
    count(*) as pitches,
    count(release_speed) as tracked_pitches,
    coalesce(sum(release_speed), 0) as release_speed_total,
    count(case when is_strike then 1 end) as strikes_thrown,
    count(case when is_swing then 1 end) as swings,
    count(case when is_whiff then 1 end) as whiffs,
    count(case when is_out_of_zone then 1 end) as pitches_out_of_zone,
    count(case when is_out_of_zone and is_swing then 1 end) as swings_out_of_zone,
    count(case when is_batted_ball and launch_speed is not null then 1 end) as tracked_batted_balls,
    count(case when is_hard_hit then 1 end) as hard_hit_balls
from {{ ref('fct_pitches') }}
where not is_automatic
group by 1, 2, 3, 4, 5, 6, 7, 8
