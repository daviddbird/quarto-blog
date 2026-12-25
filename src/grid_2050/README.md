# Would the 2050 grid keep the lights on? Project brief

**Question for page 1:** starting from the Climate Change Committee's (CCC) 2050 fleet, which assumptions turn
"resilient" into Grid Sim's "312 hours a year with some demand unmet", and how many hours does each add?

**Stage:** week 1. The weather data has been checked and accepted. Next: the CCC workbook. No model code yet.

## Weather data
Bloomfield and Brayshaw (2021), University of Reading, [dataset 321](https://doi.org/10.17864/1947.000321).
Hourly, 1950 to 2020. Chosen on 25 December 2026, and kept the same day after checking it against recorded wind output.
The open conditions below still apply.

- **Licence:** CC BY 4.0. Credit the authors, link the licence, say what was changed, and cite
  [the paper](https://doi.org/10.5194/essd-14-2749-2022).
- **Wind:** onshore and offshore are separate. Use the 2021 wind farms for today's grid, and the version that adds
  proposed farms for 2050.
- **Regions:** UK total, 12 UK regions, 5 Scottish sub-regions and 17 offshore shipping zones.
- **Known faults:** the README swaps "onshore" and "offshore" in some descriptions, and the UK solar file weighted
  by solar farm location is empty.

### First checks on the real files, 25 December 2026
- 622,392 hours in every table, with no gaps, repeats, blanks or capacity factors outside 0 to 1.
- Offshore beats onshore throughout, so the file names are right and the README descriptions are swapped.
- No step change in wind or solar between 1979-1984 and 1985-2020.
- **Wind output looks too high.** The 2021 farms average 48.6% offshore and 29.7% onshore over 1985-2020. Official
  UK load factors are 36.4% offshore and 24.1% onshore for 2025
  ([DUKES 2026, chapter 6](https://assets.publishing.service.gov.uk/media/6a6a27478319ab05f7caa1ce/DUKES_2026_Chapter_6.pdf)).
  Different years and fleets, so compare like with like before correcting.
- Each solar value covers the hour ending at its label. Shift it by an hour when joining to demand labelled by hour start.
- The Fisher shipping zone is zero throughout. Leave it out.
- `temp_recorded` is the temperature as it was. The `temp_level_` columns have the warming trend removed.

## Conditions on using it

| # | Condition | Status | What settles it |
| --- | --- | --- | --- |
| 1 | Average wind output is set to the right level | **Open** | Too high against official figures for 2010-2019 (see below). Choose the correction for today's grid, and get the CCC's 2050 capacity factors from its workbook. Show the effect on the page |
| 2 | UK solar has to be built from the 12 regions | **Open** | Installed solar by region, then a check against published UK output |
| 3 | Long still spells are captured well | **Passed for 2018-2020** | Limits: under three years, and the longest deep lull was understated. State both on the page |
| 4 | The record stops in 2020 | **Settled** | Validation uses 2020 or earlier. State on the page that it matches 36 of Grid Sim's 40 years |
| 5 | The national series is for the UK, but Northern Ireland has a separate grid | **Open** | The area covered by the CCC and Grid Sim figures. Region UKN can be left out if needed |

Condition 1 could change the answer, so settle it before running the staircase.

### Wind against recorded output, 25 December 2026
From `wind_check.py` and `notebooks/grid-2050-wind-check.ipynb`. No pass mark was set beforehand.
- **Timing (metered output, April 2018 to December 2020):** correlation 0.96 by hour and 0.98 by week. Both series
  pick the same stillest winter week, starting 23 February 2019.
- **Still spells:** over the ten stillest recorded winter weeks the average difference is under 1 percentage point, and the largest is
  6. The longest run below 10% of capacity lasted 118 hours in the record and 88 in the series.
- **Level (official UK load factors, 2010-2019):** real output was 79% of the series offshore and 92% onshore.
- **Size of the correction is unsettled.** Metered output suggests about 95% of the series overall. Official figures suggest
  79% offshore. The metered figure depends on which farms NESO's capacity covers, so treat the two as a range for now.
- **Shape of the correction:** comparing like-ranked hours, the ratio is fairly even (0.92 to 1.01) except in the stillest
  1% of hours (0.83). One multiplier may be good enough. Test how much the choice changes the hours of shortfall.

## Files
- `fetch.py` downloads the zip (1.8 GB) and writes the UK series to `data/interim/grid_2050/`.
- `notebooks/grid-2050-explore.ipynb` checks columns, row counts, gaps, ranges and labels.
- `wind_check.py` and `notebooks/grid-2050-wind-check.ipynb` compare modelled wind with recorded output. They need the
  forecast-errors data.
