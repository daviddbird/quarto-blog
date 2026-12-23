# Christmas dinner on the grid: project brief

**Question:** can you see Christmas dinner in Britain's electricity demand?

**Answer:** yes. It is the only winter day (November to February) whose recorded demand peaks
before 3pm, and the shape of the day is closest to a day between May and August, usually a Saturday.

**The claim tested:** NESO says 25 December is the only day *of winter* when demand doesn't peak at
teatime. That holds for recorded demand, 2001 to 2025. Older versions say the only day *of the year*,
which doesn't hold nationally. National Grid's version is based on its own regional network
(Midlands, South West and Wales), so it can't be tested with this data.

## Parts
1. **Shape of the day:** Christmas against the average of 1 to 20 December (recorded demand).
2. **Only winter day like it:** time of the peak for every day since 2001 (recorded demand).
3. **Closest match in shape,** same calendar year (adjusted demand).
4. **Is the peak getting later?** Yes, by roughly 20 to 30 minutes (adjusted demand).

Measures and calculations are described in tidy.py. The page is projects/christmas-dinner.

## Adding Christmas Day 2026
Run `python -m src.christmas_dinner.fetch` once NESO's daily update includes 25 December. The page
then stops on purpose, at the checks that guard captions and wording naming 2025. Update those together.

## Sources (NESO Open Data Licence)
- Historic Demand Data: one CSV a year from 2001; populated about 21 days in arrears.
- Demand Data Update: from the start of last month to today, updated daily; fills the gap.

## Caveats
- National Demand (ND) is demand met by the transmission system. Small-scale solar and wind
  reduce it. Compare with ND + NESO's embedded solar and wind estimates.
- Those estimates are modelled, may be revised, and start in 2007 (wind) and 2009 (solar).
- Scotland is included from 2001: England and Wales are a steady 90% to 92% of the total every year.
- Clock-change days have 46 or 50 half hours. Christmas is on GMT, so it is not affected.
- A peak shows when demand was highest, not why. Cooking is the likely reason, not a measured one.
