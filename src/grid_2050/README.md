# Would the 2050 grid keep the lights on? Project brief and handover

**Question for page 1:** the Climate Change Committee (CCC) says its 2050 power system copes with a 1-in-20 adverse weather year. Grid Sim, the engine
behind Run the Grid, finds demand unmet for about 312 hours a year with the same fleet. Which assumptions account for the gap?

**Stage, 26 December 2026:** the method is built, independently reviewed and corrected, and the shape of demand within the day has since been tested
(not yet reviewed). No page yet. See "What's next".

**In one sentence:** the two studies disagree less about the power stations than about how much electricity Britain needs on a freezing evening, and how
much help it can get from Europe.

## Findings so far
Every number here comes from the notebooks. Change it there first.

### 1. Same weather, different answers
Hours with demand unmet, 2050 fleet:

| Weather year | CCC | Grid Sim |
| --- | --- | --- |
| 1987 (the CCC's 1-in-20 year, used to size the fleet) | 0 | 919.5 |
| 2010 (its most adverse year) | 10 | 773 |
| 2012 (its average year) | 0 | 401.5 |

1987 and 2010 are also Grid Sim's two worst years of 1985-2024, so the choice of weather years doesn't explain the gap.

### 2. What accounts for it
Average of the three years: 2 hours with the CCC's assumptions, 693 with Grid Sim's. Shares are averaged over all 120 orders of the five steps.

| Step | Hours | Share | Share under other readings |
| --- | --- | --- | --- |
| Demand, with its flexibility | 340 | 49% | 43 to 51% |
| Imports in a shortage | 166 | 24% | 24 to 27% |
| Wind and solar output | 109 | 16% | 16 to 18% |
| Storage rule | 49 | 7% | 7 to 9% |
| Plant availability | 26 | 4% | 0 to 5% |

The ranking holds in every case tried. Order matters a lot (demand adds 157 hours if first, 498 if last), so lead the page with the average, not one order.

| Assumption | CCC, from its hourly results | Grid Sim |
| --- | --- | --- |
| Highest demand in 1987 | 138 GW, with some car charging already moved | 231 GW before flexible demand, 198 GW after |
| 12 January 1987, daily average | 114 GW | 158 GW |
| Extra demand per degree colder, 3 to 12C | 2.1 GW | 3.6 GW |
| Extra demand per degree colder, -5 to 3C | 1.3 GW | 3.8 GW |
| Imports in a shortage | about 28 GW, all of it | 17.2 GW (61.59%), and none at other times |
| Low-carbon backup, highest output | 36.0 GW | 34.6 GW |
| Storage | a least-cost model that plans ahead | charges on surplus, no foresight |

Yearly demand is much the same (767 to 775 TWh in the CCC's hourly results, 767 on average in Grid Sim). Only its timing differs.

### 3. Whose cold days are more believable?
Keep the CCC's own electricity for heating homes (140.1 TWh in 2050) and spread it across the days as 585 trial homes with heat pumps used theirs.
- Real heat pumps used about 82 watts more per home for each degree colder, and didn't level off in the coldest weather.
- Demand then rises by 3.6 GW a degree (3.4 to 3.9), close to Grid Sim's 3.6 and well above the CCC's 2.1.
- It doesn't support Grid Sim's peak: 165 to 174 GW in 1987 with the extra spread evenly through each day, against 231 before flexible demand.
  Spreading it evenly understates the peak a little: see the next section.

| Demand | Hours short, CCC's other assumptions | Hours short, Grid Sim's other assumptions |
| --- | --- | --- |
| CCC | 2 | 194 |
| CCC's heating, spread like the trial homes | 52 (37 to 88) | 503 (462 to 571) |
| Grid Sim | 159 | 693 |

The range is for heating in offices and shops, which the CCC doesn't publish. `services_estimate()` gives 19, 42 and 45 TWh three ways; 20, 30 and 45 are used.

### 4. When in the day doesn't change the answer much
The trial's half-hourly data shows which hours take the extra electricity, so the CCC's heating can be given that shape. Each day's total stays the same.

- On cold days the extra is fairly flat: each hour is 0.80 to 1.26 times the average hour, highest at 08:00 (UTC). 18:00 is 1.06.
- The 1987 peak rises to 169 to 180 GW with the trial's shape on the extra heating, and to 171 to 184 with its shape on the whole response to cold
  (range for offices and shops). The second moves the middle case's peak to 08:00.
- At 18:00, for each degree colder between -5 and 3C, demand rises 1.5 GW in the CCC's results, 3.9 in the trial and 5.0 in Grid Sim. The studies' figures
  are all demand, including car charging; the trial's is heating only.

| Middle case | Hours short, CCC's other assumptions | Hours short, Grid Sim's other assumptions |
| --- | --- | --- |
| Extra heating spread evenly | 52 | 503 |
| Trial's shape on the extra heating | 58 | 499 |
| Trial's shape on the whole response to cold | 74 | 500 |

With the shape on the extra heating and the CCC's other assumptions, leaving out 7 to 18 December 2022, using it as the only cold weather, or moving the
meter times by half an hour gives 57 to 60 hours. What else makes up Grid Sim's evening peak isn't tested.

### 5. What moves Grid Sim's own answer
One change at a time, 40-year average, from 312.4 hours: cables deliver everything 156.6; all plant always available 201.9; no cables 752.5; no flexible
demand 442.6; storage topped up 265.0; cables, plant and storage all near the CCC's 95.3. Full table: `gridsim.one_change()`.

## How far to trust it
- **Grid Sim end: exact.** `model.py` gives its published 312.3625 and 264.95 hours, and the reviewer matched it to the real engine on 24 random settings.
- **CCC end: a partial match.** For 2010 ours has 6 hours short against its 10, only 4 of them the same, and 78 GWh against 90. Its model plans ahead and ours doesn't.
- **Three weather years,** two of them the worst on record in Grid Sim. Shares may differ in ordinary years.
- **CCC limits are read off its results** as the highest values used. Its published flexible heating is a fixed schedule here, so it can't adapt when other steps change.
- **Heat pump trial:** volunteers' homes, today's insulation, one long cold spell. Its temperatures are daily averages at local weather stations: if they differ from the UK average by
  1C, the 3.6 GW becomes 3.2 to 4.0. Any CCC response to temperature that isn't heating is replaced too (in the within-day test, only in the
  "whole response" case).
- **Wind:** the Reading series tracks recorded output well (0.96 by hour, 2018-2020) but understated the longest deep lull, 88 hours against 118.

## Method review, 26 December 2026
Done in a fresh chat on commit 7c6ee26. All main results reproduced. Fixed since: the CCC's flexible heating is now its published schedule, not an assumed
rule (this was the main error); the CCC check compares which hours, not just how many; the one-change table is calculated in code; shares have a range; offices
and shops are treated like homes and their range has a source; the 1987 clock; one method for the temperature response. The CCC dataset figures, which the
review couldn't check, are now read from its file. The within-day test came after this review.
**A second review is needed on the finished page, before merging.**

## Conditions on the Reading weather data (dataset 321)

| # | Condition | Status |
| --- | --- | --- |
| 1 | Average wind output at the right level | 2050 mostly settled: the CCC's total wind is 2% to 5% below this series for the same weather. Today's grid open: real output was 79% of the series offshore on official figures, about 95% overall on metered output |
| 2 | UK solar built from the 12 regions | Open. Not needed so far |
| 3 | Long still spells captured | Passed for 2018-2020, with the limit above |
| 4 | The record stops in 2020 | Settled. It covers 36 of Grid Sim's 40 years |
| 5 | UK or Great Britain | Settled. Both studies use UK figures |

## What's next
1. **Go beyond three weather years.** Fit the CCC's demand to temperature and extend it to 1985-2020, to see whether the shares hold.
2. **Write the page:** same weather, different answers; the staircase (averages); the heat pump tests, by day and within the day; one real week,
   16 to 24 December 2010.
3. **Second review**, then send the findings to the CCC and Richard Lyon so either can correct a misreading, then publish.

**Branch:** `grid-2050`. Before the first render, merge `master` in after the wind shortfall page is published on 29 December 2026.
Don't run `quarto render` on this branch before then.

## Traps already found
- The CCC's hours are on Central European clock time, with today's summer-time dates even in 1987, and leap years drop 31 December. Its workbook doesn't say so.
- In the CCC's hourly file, `heat_flex` is a supply column. Positive means heating is being supplied from store.
- The CCC's 692 TWh leaves out network losses. Its hourly results (767 TWh) include them. The plan's comparison of 692 with the simulator's 767 was wrong.
- The Reading README swaps onshore and offshore for some files; the file names are right. Its solar values cover the hour before the label. The Fisher zone is
  zero throughout, and the UK solar file weighted by location is empty.
- The heat pump trial's energy columns are running meter totals, read at the end of each day. Its daily temperature is the
  day's average, not one reading.
- The trial's half-hourly times are UTC. About 12% of half-hourly changes are missing: only take the difference between
  neighbouring half-hours, or a gap's whole use lands in one. It doesn't say when in the half-hour the meter is read.
- `Claude outputs/` and a changed `notebooks/interconnectors-explore.ipynb` are not part of this project. Leave them out of commits.

## Sources and licences

| Source | Used for | Licence |
| --- | --- | --- |
| Bloomfield and Brayshaw (2021), University of Reading, [dataset 321](https://doi.org/10.17864/1947.000321) | Weather, 1950-2020 | CC BY 4.0. Also cite [the paper](https://doi.org/10.5194/essd-14-2749-2022) |
| CCC, [The Seventh Carbon Budget](https://www.theccc.org.uk/publication/the-seventh-carbon-budget/) and methodology report data | Fleet, hourly results, electricity by sector | Free to reproduce if accurate, in context and acknowledged |
| [Run the Grid](https://runthegrid.co.uk/) / [Grid Sim](https://github.com/grid-modeller/grid-sim), engine af7729fd7671 | Settings and half-hourly data | Data CC BY 4.0, code MIT or Apache-2.0. Credits are in `gridsim_settings.json` |
| Electrification of Heat trial, [UK Data Service SN 9210](https://doi.org/10.5255/UKDA-SN-9210-1) | Measured heat pumps | Open Government Licence v3 |
| Electrification of Heat trial, half-hourly, [UK Data Service SN 9209](https://doi.org/10.5255/UKDA-SN-9209-1) | Shape of heat pump use within the day | Open Government Licence v3 |
| DESNZ, [ECUK 2026](https://www.gov.uk/government/statistics/energy-consumption-in-the-uk-2026) | Heating in offices and shops | Open Government Licence v3 |
| BEIS (2020), [Wind powered electricity in the UK](https://assets.publishing.service.gov.uk/media/5e7b4e6d86650c743d2f6cdc/Wind_powered_electricity_in_the_UK.pdf) | Load factors, 2010-2019 | Open Government Licence v3 |
| Elexon and NESO, through the forecast-errors project | Recorded wind output | See `src/forecast_errors/README.md` |

## Run order
Data goes to `data/raw/grid_2050/` and `data/interim/grid_2050/`, both ignored by Git.

1. `python -m src.grid_2050.fetch`: Reading weather, 1.8 GB
2. `python -m src.grid_2050.ccc`: CCC workbooks, about 60 MB
3. `python -m src.grid_2050.gridsim`: Grid Sim's data, then checks our model against it. It must say PASS
4. `python -m src.grid_2050.heating`: ECUK tables. The heat pump trial CSV is downloaded by hand: see `heating.py`
5. `python -m src.grid_2050.within_day`: tidies the trial's half-hourly CSV (2.3 GB, downloaded by hand: see `within_day.py`)

| Module | Notebook (`notebooks/grid-2050-...`) | What it does |
| --- | --- | --- |
| `fetch.py` | `explore` | Weather data checks |
| `wind_check.py` | `wind-check` | Modelled wind against recorded output |
| `ccc.py` | `ccc` | The CCC's hourly results, lined up with the weather |
| `model.py`, `gridsim.py`, `staircase.py` | `staircase` | The dispatch model and the swaps between studies |
| `heating.py` | `heating` | Cold-weather demand against measured heat pumps |
| `within_day.py` | `within-day` | When in the day the heat pumps use it |

## Wording to get right
- **"Hours short", not blackouts.** Any hour with some demand unmet counts.
- **Neither study is "right".** Say what each shows under its assumptions, and use the same tests and wording for both.
- **The CCC's fleet is its illustrative pathway,** not law.
- **The three-hour standard** is an average that allows for breakdowns. Hours short at average availability is a different measure.
