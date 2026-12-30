-- Savant codes each pitch as a ball, a strike or in play. The seed says the same for thrown pitches.
-- An X on a last pitch that was not put in play, as in batter interference, is about the result of the
-- plate appearance, not about the pitch.
select pitch_key, description, result_code, is_strike
from {{ ref('int_pitch_flags') }}
where not is_automatic
    and is_strike != (result_code in ('S', 'X'))
    and not (result_code = 'X' and description != 'hit_into_play' and event is not null)
