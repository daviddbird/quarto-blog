# Would the 2050 grid keep the lights on? Project brief and handover

**Question for page 1:** the Climate Change Committee (CCC) says its 2050 power system copes with a 1-in-20 adverse weather year. Grid Sim, the engine
behind Run the Grid, finds demand unmet for about 312 hours a year with the same fleet. Which assumptions account for the gap?

**Stage, 26 December 2026:** the method is built, independently reviewed and corrected. A second review, of the drafted page and
everything added since, was done the same day: see below. The page is rendered on this branch, for a Netlify preview: `projects/grid-2050/index.qmd`. See "What's next".

**In one sentence:** the two studies disagree less about the power stations than about how much electricity Britain needs on a freezing day, and how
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
| Extra demand per degree colder, 3 to 12C, allowing for time of year | 1.0 GW | 2.6 GW |
| Extra demand per degree colder, -5 to 3C, allowing for time of year | 1.1 GW | 3.6 GW |
| Imports in a shortage | about 28 GW, all of it | 17.2 GW (61.59%), and none at other times |
| Low-carbon backup, highest output | 36.0 GW | 34.6 GW |
| Storage | a least-cost model that plans ahead | charges on surplus, no foresight |

Yearly demand is much the same (767 to 775 TWh in the CCC's hourly results, 767 on average in Grid Sim). Only its timing differs.

**Over 36 years, 1985-2020, the reasons hold.** The rule was set first: demand largest, imports second, demand's share within 10 points of 49%.

| | Hours short, CCC end | Hours short, Grid Sim end | Demand | Imports | Wind and solar | Storage | Plant |
| --- | --- | --- | --- | --- | --- | --- | --- |
| The CCC's three years | 2 | 693 | 49% | 24% | 16% | 7% | 4% |
| All 36 years | 3 | 315 | 45% | 27% | 17% | 6% | 5% |
| Range over seven versions | 1 to 5 | 315 | 44 to 48% | 26 to 29% | 13 to 19% | 6 to 7% | 4 to 5% |
| Mildest 12 years | 0 | 146 | 42% | 31% | 19% | 4% | 5% |
| Hardest 12 years | 9 | 540 | 46% | 26% | 17% | 7% | 4% |

- **33 of the 36 years use our estimate of the CCC's demand, wind and solar, not its own results.** Always say so on the page.
- Lead the page with the 36-year gap. The three published years make it look about twice as big.
- **Never publish a single year's shares:** the tests show they aren't reliable. Groups of years are fine.
- Grid Sim's end is 315 here, not 312: it covers 1985-2020 instead of 1985-2024, by the hour, with each year on its own.

### 3. Whose cold days are more believable?
Keep the CCC's own electricity for heating homes (140.1 TWh in 2050) and spread it across the days as 585 trial homes with heat pumps used theirs.
- Allowing for time of year, a trial home used 54 watts more for each degree colder between 3 and 12C, and 78 between -5 and 3C, so demand didn't level
  off in the coldest weather.
- Demand then rises by 2.5 GW a degree at 3 to 12C (2.3 to 2.7) and 3.6 GW at -5 to 3C (3.4 to 3.9). Grid Sim has 2.6 and 3.6; the CCC 1.0 and 1.1.
- The 1987 peak is 169 to 183 GW with the trial's shape within the day. Compare that with Grid Sim's 198 after flexible demand, not its 231 before: it is between the
  studies and nearer to Grid Sim than to the CCC's 141 (after its flexible heating) in 17 of 18 versions.
- **It's a harsh test of the CCC's plan,** which sized its backup for its own demand. With its other assumptions, 20 GW more backup cuts 69 to 75 hours to 6, and getting
  back to the 2 hours of its own demand takes about 26 GW (23 to 31 over the range for offices and shops). The plan has 38 GW.
- **The CCC says it itself:** section 7.5 of its report gives a further 21 GW by 2050 to meet a higher standard, judged against its most adverse weather year. That is for its
  own demand, so don't add it to our 26.
- Keeping a quarter to a half of the CCC's own response to cold as well gives 106 to 139 hours, so replacing all of it isn't harsh.
- Which study the result is nearer to depends on the other assumptions: slightly nearer to the CCC with its own, nearer to Grid Sim with Grid Sim's.

| Demand | Hours short, CCC's other assumptions | Hours short, Grid Sim's other assumptions |
| --- | --- | --- |
| CCC | 2 | 194 |
| CCC's heating, spread like the trial homes | 69 to 75 (52 to 115) | 540 to 550 (503 to 621) |
| Grid Sim | 159 | 693 |

The two middle figures keep the CCC's own seasonal pattern, or use the trial's. The range in brackets adds heating in offices and shops, which the CCC doesn't
publish. `services_estimate()` gives 19, 42 and 45 TWh three ways; 20, 30 and 45 are used.

**Corrected on 26 December 2026.** The first version used temperature alone, so it counted some of winter's extra demand as a response to cold: 2.1 and 1.3 GW a
degree for the CCC, 3.6 and 3.8 for Grid Sim, 3.6 for the trial, and 52 and 503 hours short. The conclusion is the same and a little stronger.

### 4. When in the day doesn't change the answer much
The trial's half-hourly data shows which hours take the extra electricity, so the CCC's heating can be given that shape. Each day's total stays the same.

- On cold days the extra is fairly flat: each hour is 0.79 to 1.20 times the average hour, highest at 08:00 (UTC). 18:00 is 1.01.
- The 1987 peak is 172 to 183 GW with the trial's shape on the added heating, and 169 to 181 with its shape on the whole response to cold. It stays at 19:00
  in every case. The ranges cover offices and shops, and both seasonal patterns.
- At 18:00, for each degree colder between -5 and 3C, demand rises 1.1 GW in the CCC's results, 3.6 in the trial and 4.6 in Grid Sim. The studies' figures
  are all demand, including car charging; the trial's is heating only.

| Middle case | Hours short, CCC's other assumptions | Hours short, Grid Sim's other assumptions |
| --- | --- | --- |
| Extra heating spread evenly | 69 to 75 | 540 to 550 |
| Trial's shape on the added heating | 74 to 80 | 539 to 550 |
| Trial's shape on the whole response to cold | 74 to 88 | 532 to 543 |

As in finding 3, each range runs from keeping the CCC's own seasonal pattern to using the trial's. With the CCC's own, and its other assumptions, leaving out 7 to
18 December 2022, using it as the only cold weather, or moving the meter times by half an hour gives 70 to 77 hours. What else makes up Grid Sim's evening
peak isn't tested.

**Corrected on 26 December 2026,** as in finding 3. The first version gave 52, 58 and 74 hours, and 503, 499 and 500. The conclusion is the same, but the first
version moved one peak to 08:00 and this doesn't. Use section 5 of the notebook, not sections 2 to 4.

### 5. Some neighbours are often cold and still too
In Grid Sim's hours short, 1985-2020, against a normal winter (November to March). Cold and still: coldest quarter and least windy quarter of that country's own winters.

| | Cold and still, normal winter | Cold and still, Britain short |
| --- | --- | --- |
| Netherlands, Belgium, Germany | 10% | 43 to 47% |
| Denmark | 11% | 31% |
| Norway, Ireland, France | 8 to 10% | 25 to 27% |

- **Weather only.** It doesn't show how much power they'd have to spare, so it doesn't say whether 28 or 17 GW is right.
- **The CCC's model simulates European power systems in the same weather** (methodology report, chapter 10), so its imports already allow for this. Say so on the page.
- In the CCC's own 10 hours short, all in December 2010, the cables were almost full although six of the seven neighbours were mostly cold and still. France never was.
- Don't call the Netherlands, Belgium and Germany the "nearest" neighbours: Ireland and France are nearer.
- The pattern holds with onshore wind only, and with cold and still set at a tenth or a third.

**If homes need less or more electricity for heating** than the CCC expects, with real heat pumps' pattern and its other assumptions: 10% less gives 32 to 36 hours short,
as expected 69 to 75, 10% more 124 to 139.

### 6. What moves Grid Sim's own answer
One change at a time, 40-year average, from 312.4 hours: cables deliver everything 156.6; all plant always available 201.9; no cables 752.5; no flexible
demand 442.6; storage topped up 265.0; cables, plant and storage all near the CCC's 95.3. Full table: `gridsim.one_change()`.

## How far to trust it
- **Grid Sim end: exact.** `model.py` gives its published 312.3625 and 264.95 hours, and the reviewer matched it to the real engine on 24 random settings.
- **CCC end: a partial match.** For 2010 ours has 6 hours short against its 10, only 4 of them the same, and 78 GWh against 90. Its model plans ahead and ours doesn't.
- **Three published weather years,** all worse than usual: Grid Sim's median year in 1985-2020 is about 245 hours short. The other 33 rest on our estimate.
- **The estimate, tested by predicting each published year from the other two:** demand on days below 3C is right to 0.1 GW on average (1.3 GW on a typical
  day), wind has an hourly correlation of 0.97, and each share is within about 1 point over the three years together. In a single year, some combinations are out by up to 99 hours.
  It was changed twice after the first run, which had already passed: bank holidays were added, and Reading's regions replaced its UK wind series.
- **Its flexible heating is left out.** Moving the CCC's highest daily amount every day helped too much in the tests, so that is only a check.
- **Backup fuel isn't limited** in our model or in Grid Sim. Grid Sim's backup produces about 87 TWh a year, against 48 to 79 in the CCC's three years. Not tested, because
  the CCC leaves open whether it burns hydrogen or gas with carbon capture. A limit could only add hours short, and both studies' published results are as they stand.
- **Richard Lyon's article "Flying Blind" (July 2026) uses other settings.** Its main case (`...40y-heated.toml`, engine 26eb6a0) has no help from cables and no flexible demand:
  1,751 TWh unmet over 40 years. The website's `plan2050` (`...40y-heated-central.toml`, engine af7729f) has both: 240 TWh. Taking both away from the website's version
  gives 1,053, so that is only part of the difference. Ask him about the rest. Don't compare the two on the page.
- **Past weather, not a forecast.** The temperatures are as recorded, with no allowance for a warmer 2050.
- **CCC limits are read off its results** as the highest values used. Its published flexible heating is a fixed schedule here, so it can't adapt when other steps change.
- **Heat pump trial:** volunteers' homes, today's insulation, one long cold spell. Its temperatures are daily averages at local weather stations: if they differ from the UK average by
  1C, the first version's 3.6 GW becomes 3.2 to 4.0. Any CCC response to temperature that isn't heating is replaced too (in the within-day test, only in the
  "whole response" case).
- **Wind:** the Reading series tracks recorded output well (0.96 by hour, 2018-2020) but understated the longest deep lull, 88 hours against 118.

## Method review, 26 December 2026
Done in a fresh chat on commit 7c6ee26. All main results reproduced. Fixed since: the CCC's flexible heating is now its published schedule, not an assumed
rule (this was the main error); the CCC check compares which hours, not just how many; the one-change table is calculated in code; shares have a range; offices
and shops are treated like homes and their range has a source; the 1987 clock; one method for the temperature response. The CCC dataset figures, which the
review couldn't check, are now read from its file. The within-day test, the 36-year comparison, the time of year in findings 3 and 4, and the neighbours' weather came after this review.

## Page review, 26 December 2026
Done in a fresh chat on commit 6fefa9d. The main result held up in its own separate code: demand 45 to 47%, imports 27 to 30%. Fixed since, on the page:
- the peak is compared like for like (198 GW, not 231), which changed that finding
- the heat pump result is given under both sets of other assumptions, and with extra backup
- "nearest neighbours" is gone, and the CCC's 10 hours are described more fully
- the CCC's reliability standard is mentioned, and "about 3 hours" has its range (1 to 5)
- Lyon's figures are said not to be comparable. Even his most generous case leaves more demand unmet than the website version

Not taken up: crediting the CCC with a 30-day wind drought test. Carbon Brief describes that for its earlier work on 2035, and it isn't confirmed for 2050.

A recheck of commit 0fc8025 the same day found two errors, both fixed: 20 GW of backup was said to cover the trial homes' extra demand (it takes about 26), and the CCC's
own 21 GW was missing. The daily amounts are 69% of the demand step on average, 46 to 78% at the two ends.
Layout, phone width and accessibility were checked on the rendered page on 29 December 2026 and fixed. The two problems left are in the site's search box, on every page.

## Conditions on the Reading weather data (dataset 321)

| # | Condition | Status |
| --- | --- | --- |
| 1 | Average wind output at the right level | 2050 mostly settled: the CCC's total wind is 2% to 5% below this series for the same weather. Today's grid open: real output was 79% of the series offshore on official figures, about 95% overall on metered output |
| 2 | UK solar built from the 12 regions | Open. Not needed so far |
| 3 | Long still spells captured | Passed for 2018-2020, with the limit above |
| 4 | The record stops in 2020 | Settled. It covers 36 of Grid Sim's 40 years |
| 5 | UK or Great Britain | Settled. Both studies use UK figures |

## What's next
The analysis is finished, and `master` has been merged in since the wind shortfall page was published on 29 December 2026.

1. **Open the pull request** for a Netlify preview, but don't merge it.
2. **Send the emails** to the CCC and Richard Lyon with the preview link, about 5 January 2027, asking for corrections by 15 January.
3. **Publish on 19 January 2027** by merging the pull request. If that date moves, change `date` in the page and render again.

**Branch:** `grid-2050`.

## Traps already found
- The CCC's hours are on Central European clock time, with today's summer-time dates even in 1987, and leap years drop 31 December. Its workbook doesn't say so.
- The CCC's demand includes flexible car charging its model has already placed, mostly in windy or sunny hours. Take it off before fitting demand to temperature.
- Demand is higher in midwinter than in spring at the same temperature. Fit the time of year too, or cold gets the credit.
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
6. `python -m src.grid_2050.page`: every figure on the page, about five minutes

| Module | Notebook (`notebooks/grid-2050-...`) | What it does |
| --- | --- | --- |
| `fetch.py` | `explore` | Weather data checks |
| `wind_check.py` | `wind-check` | Modelled wind against recorded output |
| `ccc.py` | `ccc` | The CCC's hourly results, lined up with the weather |
| `model.py`, `gridsim.py`, `staircase.py` | `staircase` | The dispatch model and the swaps between studies |
| `heating.py` | `heating` | Cold-weather demand against measured heat pumps |
| `within_day.py` | `within-day` | When in the day the heat pumps use it |
| `more_years.py` | `more-years` | Tests of the estimate of the CCC's side in years it didn't publish |
| `europe.py` | none | The neighbours' weather when Grid Sim's Britain is short |
| `page.py` | none | Works out every figure on the page and saves it for `index.qmd` to read |
| `more_years.py` | `36-years` | The comparison over 1985-2020, and finding 3 allowing for time of year |

## Wording to get right
- **"Hours short", not blackouts.** Any hour with some demand unmet counts.
- **Neither study is "right".** Say what each shows under its assumptions, and use the same tests and wording for both.
- **The CCC's fleet is its illustrative pathway,** not law.
- **The three-hour standard** is an average that allows for breakdowns. Hours short at average availability is a different measure.
