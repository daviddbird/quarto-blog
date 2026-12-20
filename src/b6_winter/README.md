# Project brief: who gets turned down north of B6 across a whole winter?

Follow-on to `projects/grid-constraints/`. Page slug: `projects/b6-winter/`.

## Question

Across the energy-industry winter (1 Nov to 31 Mar), how often is the B6 constraint
met by turning down gas north of the boundary (e.g. Peterhead) rather than wind? And
who pays whom: Scottish units paying NESO (positive bid prices when wholesale prices
are high, as on 7 Dec 2026) or NESO paying wind to switch off?
Suggested by LinkedIn commenter John D.

Build and test on winter 2025-26; re-run for 2026-27 once complete (early April 2027).
Dec-Feb as a sub-view.

## Measures (by day and half-hour)

- MWh turned down north of B6 by fuel (gas, wind, pumped storage, hydro)
- share of days where gas turn-down exceeds wind
- payment direction by fuel (EBOCF sign: positive = NESO pays the unit)
- relation to wind output (FUELHH), wholesale price (MID, APX) and B6 (SCOTEX)
  day-ahead flow against limit
- NESO daily thermal constraint costs as context

## Stages

1. `python -m src.b6_winter.fetch --start 2025-11-01 --end 2025-11-07` test week, then
   `--winter 2025 --neso` for the full winter. Days on disk are skipped on re-runs.
2. `src/b6_winter/tidy.py` builds the tables (units and locations, unit half-hours,
   north-of-B6 daily and half-hourly, daily context); hand labels are in `tidy.MANUAL`.
   `notebooks/b6-winter-explore.ipynb` explores them and checks 7 Dec 2026 against the
   published figures once that day is fetched.
3. `projects/b6-winter/index.qmd`, plus 1080x1350 LinkedIn infographic. Policy-neutral.

## Caveats

- Indicative volumes and cashflows include energy balancing as well as constraint
  actions; use `soFlag` and location, and say what's approximate.
- Day-ahead B6 flows are forecasts and since 22 Apr 2024 exclude constraint actions.
- FUELHH wind is GB transmission-metered wind, not wind north of B6 alone.
