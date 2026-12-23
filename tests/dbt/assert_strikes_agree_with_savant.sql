-- Savant codes each pitch as a ball, a strike or in play. The seed says the same for thrown pitches.
select pitch_key, description, result_code, is_strike
from {{ ref('int_pitch_flags') }}
where not is_automatic and is_strike != (result_code in ('S', 'X'))
