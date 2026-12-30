{% docs __overview__ %}

# Baseball analytics warehouse

Every MLB Statcast pitch from 2021 to 2026, as a star schema.

- **Start with `baw_analytics`.** It holds two facts (`fct_`), four dimensions (`dim_`), four marts
  (`tbl_`) and `data_freshness`. The other datasets are steps on the way there.
- **Filter on `game_type = 'R'`** for the regular season. The facts, `dim_game` and the marts hold
  all game types, and many preseason games were not fully tracked.
- **Add up counts, not rates.** The marts keep the numerator and the denominator of each rate.

`models/README.md` explains the grains, the joins and the rules. `metrics/catalog.yml` defines the 12
metrics. The graph at the bottom right shows how the models depend on each other.

{% enddocs %}
