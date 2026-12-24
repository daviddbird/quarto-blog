# Project brief: the wind was there, it was switched off

Page: `projects/wind-shortfall/index.qmd`. Follows `projects/forecast-errors/` and `projects/b6-winter/`.

## Question

On 24-27 November 2026 Britain's wind output was well below the day-ahead forecast. How much of
that was wind that didn't blow, and how much was wind that was switched off?
Prompted by a LinkedIn post by Bartolomé Mestre Fons.

## Steps, from the repo root

1. `python -m src.wind_shortfall.fetch`: accepted bids, metered wind and system prices (Elexon)
2. `python -m src.wind_shortfall.split`: the split, and `split_hourly.parquet`
3. `python -m src.wind_shortfall.settlement`: settlement metering by wind unit, for NESO's own forecast
4. `python -m src.wind_shortfall.neso`: NESO's own record of wind turned down, as a check
5. `python -m src.wind_shortfall.map_data`: wind at 100 m (Open-Meteo) and hours by wind farm
6. `python -m src.wind_shortfall.animation_data`: `projects/wind-shortfall/animation-data.json`

Forecasts come from `src.forecast_errors.fetch`, winter 2025-26 from `src.b6_winter.fetch --winter 2025`.

## Notes

- Available wind = metered output + accepted bids on wind units.
- Each forecast has its own meters: WINDFOR with FUELHH (operational), NESO's incentive forecast with B1610
  (settlement). Don't mix them.
- `projects/wind-shortfall/animation.js` draws both the page's animation and the LinkedIn video.
- NESO's daily thermal constraint volume is not a stand-in for wind: it covers all fuels.
