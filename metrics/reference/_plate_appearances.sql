-- One row per plate appearance, from the pitch that has its result. The batting references start from this.
-- A strikeout belongs to whoever batted before there were two strikes, which is rarely someone else.
-- A pitch that hits the batter is a result by itself. Savant once left the result empty.
select
    case when r.events like 'strikeout%' then coalesce(b.batter, r.batter) else r.batter end as batter,
    r.events,
    r.type = 'X' and r.launch_speed is not null as is_tracked,
    r.launch_speed,
    r.events not in (
        'walk', 'intent_walk', 'hit_by_pitch', 'catcher_interf', 'sac_fly', 'sac_fly_double_play', 'sac_bunt',
        'sac_bunt_double_play'
    ) and coalesce(r.des, '') not like '%reaches on a defensive shift violation%'
    and coalesce(r.des, '') not like '%reaches on an interference error%' as is_at_bat,
    case r.events when 'single' then 1 when 'double' then 2 when 'triple' then 3 when 'home_run' then 4 else 0 end as bases,
    r.events in ('walk', 'intent_walk', 'hit_by_pitch') as is_free_base,
    r.events in ('sac_fly', 'sac_fly_double_play') as is_sacrifice_fly
from (
    select * replace (case when description = 'hit_by_pitch' and events is null then description else events end as events)
    from baw_raw.statcast
    where {where}
) as r
left join (
    select
        game_pk,
        at_bat_number,
        batter,
        row_number() over (partition by game_pk, at_bat_number order by pitch_number desc) as n
    from baw_raw.statcast
    where {where} and strikes < 2
) as b on b.game_pk = r.game_pk and b.at_bat_number = r.at_bat_number and b.n = 1
where r.events is not null and r.events != 'truncated_pa'
