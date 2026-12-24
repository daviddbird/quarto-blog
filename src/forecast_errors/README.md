# Project brief: Is Britain's grid getting harder to forecast?

Page: `projects/forecast-errors/index.qmd`. Follows on from `projects/grid-constraints/`.

## The claim

The Times (14 Dec 2026) reported that NESO control room engineers told the board the gap
between forecast and actual supply and demand is widening, and the grid may not be
operable by the end of 2027 without significant changes.

## Questions

1. Are day-ahead wind and demand forecast errors growing, in MW and relative to the fleet?
2. Are they worse in winter or at the evening peak?
3. How much of the wind "error" is curtailment?
4. How do errors relate to constraint costs?

## Data

| Source | Dataset | Use |
|---|---|---|
| NESO | Historic day-ahead wind forecasts (Apr 2018 on) | Wind capacity only (see correction) |
| NESO | Day-ahead half-hourly demand forecast performance (Apr 2021 on) | Demand forecast and outturn |
| NESO | Historic day-ahead demand forecasts (cardinal points, 2018 on) | Fetched, not yet used |
| Elexon | FUELHH WIND | Metered wind outturn |
| Elexon | WINDFOR (morning publications) | Main wind forecast, hourly |
| NESO | Constraint breakdown (from grid_constraints) | Curtailment volume and costs |

API notes (from `probe.py`): FUELHH and WINDFOR accept at most 7 days per request,
INDO 28 days. NDF and TSDF return nothing before about 2023. AGWS returns nothing for
2026, and DGWS is inconsistent after 2022.

## Code

- `fetch.py`: downloads everything to `data/raw/forecast_errors/` and writes Parquet to
  `data/interim/forecast_errors/`. Reruns skip chunks already on disk.
- `tidy.py`: joins and definitions, shared by the notebook and the page.
- `probe.py`: one-off endpoint checks.

## Correction, 24 December 2026

The first version compared NESO's incentive forecast with FUELHH. They cover different wind farms:
that forecast is judged against settlement metering (B1610). WINDFOR goes with FUELHH (both
operational metering), and is now the main series. The notebook predates this change.
