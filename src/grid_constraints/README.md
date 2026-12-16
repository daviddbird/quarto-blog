# Project brief: Paid to switch off — a day at the B6 bottleneck

Working title. The page will live at `projects/grid-constraints/index.qmd`.

## The story

Scotland often generates more wind power than the transmission network can carry
south. The main pinch point is the B6 boundary between Scotland and England. When
flows would exceed what B6 can take, NESO (the system operator) pays Scottish wind
farms to turn down (accepted *bids*) and pays generators south of the boundary,
mostly gas, to turn up (accepted *offers*). Consumers pay for both through
balancing costs.

The idea came from a video on grid pressure that showed this happening on
7 December, with Scottish wind constrained off while southern gas plants fired up.

## Questions

1. **The bottleneck.** What is B6's limit, how often is it reached, and how far below
   its headline capability does it run?
2. **A day in the life.** On a windy day (start with 7 Dec 2026), how did B6 flow and
   limit, the generation mix and system actions move half-hour by half-hour?
3. **Who got paid to do what.** Which BM units were turned down and turned up, where
   are they, and what were the indicative cashflows?
4. **The cost.** How have thermal constraint costs changed since 2019-20?
5. **Closing note (prose only).** What's being built to ease it (e.g. Eastern HVDC links)?

## Data

| Source | Dataset | Use |
|---|---|---|
| Elexon Insights API | FUELHH | generation by fuel, half-hourly |
| Elexon Insights API | BOALF | acceptances per BM unit; `soFlag` marks system actions |
| Elexon Insights API | DISPTAV, EBOCF | indicative bid/offer volumes and cashflows per unit |
| Elexon Insights API | `/reference/bmunits/all` | fuel type, lead party, GSP group |
| NESO data portal | Day Ahead Constraint Flows and Limits | B6 flow vs limit, half-hourly |
| NESO data portal | Constraint Breakdown Costs and Volume | daily cost by type (thermal, voltage, inertia) |
| NESO data portal | OTF Network Congestion data | weekly actual boundary limits |
| DESNZ | Renewable Energy Planning Database (REPD) | wind farm locations (later stage) |

Attribution: "Contains BMRS data © Elexon Limited copyright and database right";
NESO data under the NESO Open Data Licence.

## Caveats to state on the page

- Day-ahead boundary flows are forecasts made before the day. They don't reflect
  later changes, and since 22 April 2024 they ignore expected constraint actions.
- Indicative volumes and cashflows (DISPTAV, EBOCF) include energy balancing as well
  as constraint actions. Use `soFlag` and location to separate them, and say what's
  approximate.
- BM unit to wind farm matching is an entity-matching job (unit IDs, REPD names,
  lead parties), much like the waste operator project. Keep the hand labels local if
  they turn out to be messy.

## Stages

1. `python -m src.grid_constraints.fetch` pulls the Elexon day(s) and NESO datasets.
2. `notebooks/grid-constraints-explore.ipynb`: check columns, find the B6 constraint
   group, chart the day, rank constrained-off units.
3. Match BM units to REPD locations; map turned-down vs turned-up units.
4. Extend from one day to a winter to see how typical 7 Dec was.
5. Write `projects/grid-constraints/index.qmd`; usual workflow (branch, render,
   privacy sweep, PR, Netlify preview, squash merge).
