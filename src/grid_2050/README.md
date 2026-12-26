# Would the 2050 grid keep the lights on? Project brief

**Question for page 1:** starting from the Climate Change Committee's (CCC) 2050 fleet, which assumptions turn
"resilient" into Grid Sim's "312 hours a year with some demand unmet", and how many hours does each add?

**Stage:** week 2. The first staircase is built, and cold-weather demand has been tested against measured heat pumps.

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
| 1 | Average wind output is set to the right level | **2050 mostly settled, today open** | 2050: for the same weather the CCC's total wind is 2% to 5% below the Reading series (see below). Today: choose between the two estimates below, and show the effect |
| 2 | UK solar has to be built from the 12 regions | **Open** | Installed solar by region, then a check against published UK output |
| 3 | Long still spells are captured well | **Passed for 2018-2020** | Limits: under three years, and the longest deep lull was understated. State both on the page |
| 4 | The record stops in 2020 | **Settled** | Validation uses 2020 or earlier. State on the page that it matches 36 of Grid Sim's 40 years |
| 5 | The national series is for the UK, but Northern Ireland has a separate grid | **Settled** | Use the UK throughout. The CCC's figures cover the UK, and Grid Sim's published 2050 scenario uses them unadjusted |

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

## What the CCC's own model shows, 26 December 2026
From `ccc.py` and `notebooks/grid-2050-ccc.ipynb`. The CCC published hourly results for 2012 (average), 1987 (1-in-20, used
to size the fleet) and 2010 (the most adverse year).
- **Shortfalls with the 2050 fleet:** none in 2012 or 1987. In 2010, 10 hours on 20 and 21 December, 89.5 GWh in total and 14.9 GW at
  worst.
- **Imports are assumed close to fully available when it matters:** 27.7 to 28.2 GW in all 10 hours, against 27.9 GW of capacity.
- **Backup** peaks at 36.0 GW of 38.3 GW. **Electrolysis** is almost off in the hardest 100 hours of each year (under 2 GW).
- **Demand** is 767 to 775 TWh before electrolysis, with a peak of 131 to 138 GW. The yearly total is close to the simulator's 767 TWh, which
  includes network losses, so drop the plan's comparison with 692 TWh. **The shape is very different: see the next section.**
- **Wind level:** offshore is 90% to 94% of the Reading series and onshore 120% to 127%. The CCC's wind is probably shown after curtailment.
- **Calm hours:** the CCC's calmest hours are windier than the Reading series. It matters less than it sounds: in the CCC's 100
  hardest hours of each year the two are within 3 GW on average. A possible minor step in the staircase.
- **Same weather:** 1987 and 2010 are the two least windy years of 1985-2020 in the Reading series too.
- **Clock:** the hours fit Central European clock time, and leap years drop 31 December. The workbook doesn't say so.

**An extra check for the model:** given the CCC's own demand, wind and settings, it should reproduce the CCC's 0, 0 and 10 hours.

## What Grid Sim assumes, 26 December 2026
Read from Run the Grid (https://runthegrid.co.uk, engine 0.2.0, commit af7729fd7671), which runs Grid Sim in the browser and carries its full
settings. Its data is CC BY 4.0 and its code MIT or Apache-2.0. The "2050 plan" preset reproduces the published figures: 312.4 hours a year, 265.0 and
547.9 under the other two storage rules. The scenario file it names (`ccc-cb7-bp-2050-40y-heated-central.toml`) isn't in the public repository.

**Same weather, different verdicts.** Hours with demand unmet:

| Weather year | CCC | Grid Sim |
| --- | --- | --- |
| 1987 | 0 | 919.5 |
| 2010 | 10 | 773 |
| 2012 | 0 | 401.5 |

1987 and 2010 are also Grid Sim's two worst years of 1985-2024. So the choice of weather years doesn't explain the gap.

**Settings side by side**

| Assumption | CCC, from its hourly results | Grid Sim |
| --- | --- | --- |
| Highest demand, same three years | 131 to 138 GW, partly smoothed by flexible car charging | 192 to 231 GW before flexible demand, 160 to 198 GW after |
| Coldest days of January 1987, daily average | 120 GW | 158 GW |
| Imports in a shortage | about 28 GW, all of it | 17.2 GW (61.59%), and none at any other time |
| Low-carbon backup, highest output | 36.0 GW | 34.6 GW |
| Nuclear, highest output | not shown alone: 11.7 GW with biomass | 8.3 GW, plus 1.1 GW of biomass with carbon capture |
| Storage | a least-cost model: how far ahead it sees is still to check | charges on surplus, no foresight |

**One change at a time in Grid Sim** (hours a year, average of 40 years; base 312.4)

| Change | Hours |
| --- | --- |
| Cables deliver all 28 GW in a shortage | 156.7 |
| No cables | 752.5 |
| All plant always available | 201.9 |
| Demand 10% lower in every hour | 138.5 |
| Nuclear and biomass with carbon capture at 95% | 273.6 |
| Backup at 94% | 287.6 |
| Top-up storage rule | 264.9 |
| No flexible demand | 442.6 |
| Cables at 100%, nuclear and other firm plant at 95%, backup at 94%, top-up storage, together | 94.8 |

With all those supply settings together, 2010 still has 233.5 hours short against the CCC's 10. The largest remaining difference found so far is how
sharply demand rises in cold weather. Not yet tested directly: that needs the CCC's demand run through the same model.

## Our model and the first staircase, 26 December 2026
`model.py` is a small dispatch model. `gridsim.py` fetches Run the Grid's data file and checks the model against it.
- **Grid Sim:** an exact match, 312.3625 hours a year, 264.95 with the top-up rule, and 919.5, 773 and 401.5 hours for 1987, 2010 and 2012.
- **CCC:** 0, 3 and 0 hours against its 0, 10 and 0. Its flexible heating and demand response had to be assumed. Other readings give 0 to 17 hours.

**What accounts for the gap** (`staircase.py`, `notebooks/grid-2050-staircase.ipynb`). Average of the three weather years, about 1 hour short with the CCC's
assumptions and 693 with Grid Sim's:

| Step | Added first | Added last | Average of all 120 orders | Share |
| --- | --- | --- | --- | --- |
| Demand, with its flexibility | 158 | 498 | 344 | 50% |
| Imports in a shortage | 27 | 290 | 164 | 24% |
| Wind and solar output | 6 | 211 | 110 | 16% |
| Storage rule | 0 | 79 | 47 | 7% |
| Plant availability | 3 | 42 | 26 | 4% |

- **Order matters a lot,** because the steps make each other worse. The page should lead with the average of all orders, not one order.
- **Why demand:** Grid Sim's rises by 3.3 GW for each degree colder (3 to 12C), the CCC's by 2.0 GW. On the ten coldest days of each year it peaks at
  about 194 GW in the evening before flexible demand, against 124 GW.
- **Limits:** three weather years, two of them the worst in Grid Sim's record, so the shares may differ in ordinary years. The model doesn't say whose
  demand is more realistic. That is the next question.

## Whose cold days are more believable? 26 December 2026
From `heating.py` and `notebooks/grid-2050-heating.ipynb`. Measured heat pumps: Electrification of Heat trial, daily data 2020-2023, UK Data
Service SN 9210, Open Government Licence. 585 homes used, 151 left out because they also have a boiler.
- **Real heat pumps:** about 82 watts more per home for each degree colder, and the same in the coldest weather (-15 to 3C) as in mild (3 to 12C).
  Heat per unit of electricity falls from about 3.1 at 9C to 2.1 at -5C.
- **The test:** keep the CCC's own yearly electricity for heating homes (140 TWh in 2050) and spread it across the days as the trial homes did.
  Demand then rises by 2.9 to 4.1 GW for each degree colder (3 to 12C). The CCC has 2.1 and Grid Sim 3.6. The range is for heating in offices and
  shops, which the CCC doesn't publish separately: 0, 20 or 40 TWh.
- **So on day-to-day response, the evidence is nearer Grid Sim.** The CCC's demand levels off below 3C, to 1.3 GW a degree. Averaging temperature
  over five days raises its response a little, but it stays at about half of Grid Sim's.
- **It doesn't support Grid Sim's peak.** The test gives 157 to 177 GW for 1987, against 231 GW before flexible demand (198 after). But the test
  keeps the CCC's shape within each day, so it understates the evening peak.

Hours short, average of 1987, 2010 and 2012:

| Demand | CCC's other assumptions | Grid Sim's other assumptions |
| --- | --- | --- |
| CCC | 1 | 195 |
| CCC's heating, spread like the trial homes | 38 (22 to 87) | 477 (363 to 594) |
| Grid Sim | 159 | 693 |

**Limits:** volunteers' homes, one long cold spell, today's insulation. Shape within the day not tested. Offices and shops assumed to behave like homes.
**To do:** find a source for heating in offices and shops; test the shape within the day with the trial's 30-minute data (SN 9209).

## Files
- `fetch.py` downloads the zip (1.8 GB) and writes the UK series to `data/interim/grid_2050/`.
- `notebooks/grid-2050-explore.ipynb` checks columns, row counts, gaps, ranges and labels.
- `wind_check.py` and `notebooks/grid-2050-wind-check.ipynb` compare modelled wind with recorded output. They need the
  forecast-errors data.
- `ccc.py` and `notebooks/grid-2050-ccc.ipynb` fetch and check the CCC's capacity figures and hourly results.
- `model.py` is the dispatch model. `gridsim.py` fetches Grid Sim's settings and data and checks the model against them.
- `staircase.py` and `notebooks/grid-2050-staircase.ipynb` swap assumptions between the two studies.
- `heating.py` and `notebooks/grid-2050-heating.ipynb` test cold-weather demand against measured heat pumps.
