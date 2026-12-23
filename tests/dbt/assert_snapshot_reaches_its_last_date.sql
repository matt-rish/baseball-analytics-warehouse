-- A clock cannot tell whether a finished snapshot is up to date, so this looks at its last date.
select first_date, through_date, expected_through_date
from {{ ref('data_freshness') }}
where not reaches_last_date
