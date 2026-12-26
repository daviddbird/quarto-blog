"""From the CCC's answer to Grid Sim's, one assumption at a time.

Both studies cover the weather of 1987, 2010 and 2012, so every assumption can be swapped for those years.
Each is set either the CCC's way or Grid Sim's way:

* demand   the hourly demand, with the flexibility that goes with it. They are swapped together, because the
           CCC's demand already has car charging moved off the peak and Grid Sim's doesn't.
* wind     wind and solar output (the fleet is the same; the output from the same weather isn't)
* imports  the most the cables deliver in a shortage: 28.2 GW or 17.2 GW
* plant    nuclear, backup and other plant, after breakdowns and repairs
* storage  whether storage can be topped up from spare plant (the CCC's model plans ahead: this is the nearest
           simple rule) or only charges from surplus wind and solar

The CCC settings are read off its hourly results, not published as limits, so they are a judgement. CCC_HEAT and
CCC_TURN_DOWN matter most to the CCC end: see variants().
"""
from itertools import combinations
from math import factorial

import duckdb
import numpy as np
import pandas as pd

from src.grid_2050 import gridsim
from src.grid_2050.fetch import OUT
from src.grid_2050.model import Settings, hours_short, run, shift

STEPS = ["demand", "imports", "wind", "storage", "plant"]
YEARS = [1987, 2010, 2012]
PUBLISHED = pd.DataFrame({"CCC": [0, 10, 0], "Grid Sim": [919.5, 773.0, 401.5]}, index=YEARS)

# Highest values in the CCC's 2050 hourly results, GW
CCC_IMPORTS = 28.16
CCC_NUCLEAR_BIOMASS, CCC_ALWAYS_ON = 11.7, 7.8
CCC_OTHER, CCC_BACKUP = 2.4, 36.03
CCC_TURN_DOWN = 4.2             # demand response: customers paid to use less
CCC_HEAT = (13.8, 24)           # the most heating demand moved in an hour, and within how many hours (assumed)


def inputs():
    """Hourly demand and output for each weather year, both ways, on the CCC's 8,760 hours."""
    d, info = gridsim.load()
    preset = info["presets"][gridsim.PRESET]
    supply = pd.Series(gridsim.renewables(d, preset), index=d.index).resample("h").mean()
    demand = d["demand_gw"].astype("float64").resample("h").mean()
    c = duckdb.sql(f"SELECT * FROM '{(OUT / 'ccc_hourly.parquet').as_posix()}' WHERE year = 2050 ORDER BY weather_year, hour").df()
    out = {}
    for y, x in c.groupby("weather_year"):
        t = x["time_utc"].where(x["time_utc"].notna(), x["time_utc"].shift(1) + pd.Timedelta(hours=1))
        out[int(y)] = pd.DataFrame({
            "ccc_demand": x["demand"].values, "ccc_hydro": x["hydro"].values,
            "ccc_supply": x[["wind_onshore", "wind_offshore", "solar"]].sum(axis=1).values,
            "gs_demand": demand.reindex(t).values, "gs_supply": supply.reindex(t).values}, index=pd.DatetimeIndex(t, name="time_utc"))
    return out, gridsim.settings(preset)


def simulate(x, gs, swapped, heat=CCC_HEAT, turn_down=CCC_TURN_DOWN):
    """Demand unmet in each hour, with the steps in `swapped` set Grid Sim's way and the rest the CCC's."""
    unknown = set(swapped) - set(STEPS)
    if unknown:
        raise ValueError(f"unknown steps: {unknown}")
    extra = 0.0
    if "demand" in swapped:
        demand, s = x["gs_demand"], Settings(stores=gs.stores, flexible=gs.flexible, flexible_hours=gs.flexible_hours)
    else:
        demand, s, extra = x["ccc_demand"], Settings(stores=gs.stores, flexible=heat[0], flexible_hours=heat[1]), turn_down
    supply = x["gs_supply"] if "wind" in swapped else x["ccc_supply"]
    if "plant" in swapped:
        s = s.but(must_run=gs.must_run, plant=gs.plant + extra)
    else:
        s = s.but(must_run=CCC_ALWAYS_ON, plant=CCC_NUCLEAR_BIOMASS - CCC_ALWAYS_ON + CCC_OTHER + CCC_BACKUP + extra)
        supply = supply + x["ccc_hydro"]
    s = s.but(imports=gs.imports if "imports" in swapped else CCC_IMPORTS,
              storage_rule="surplus" if "storage" in swapped else "top_up")
    return run(demand.values, supply.values, s, step=1)


def every_combination(data, gs):
    """Hours short in each weather year for all 32 combinations of the five steps."""
    rows = {}
    for n in range(len(STEPS) + 1):
        for k in combinations(STEPS, n):
            rows[frozenset(k)] = {y: hours_short(simulate(x, gs, k), 1) for y, x in data.items()}
    return rows


def in_order(table, order=STEPS):
    """Hours short as each step is added in turn."""
    out, k = [("the CCC's assumptions", table[frozenset()])], []
    for step in order:
        k.append(step)
        out.append((f"+ {step}", table[frozenset(k)]))
    d = pd.DataFrame([v for _, v in out], index=[n for n, _ in out])
    d["average"] = d.mean(axis=1)
    d["added"] = d["average"].diff()
    return d


def contributions(table):
    """What each step adds on its own, when added last, and averaged over all 120 possible orders."""
    n, none, full = len(STEPS), frozenset(), frozenset(STEPS)
    mean = {k: np.mean(list(v.values())) for k, v in table.items()}
    rows = {}
    for s in STEPS:
        fair = sum(factorial(len(k)) * factorial(n - len(k) - 1) / factorial(n) * (mean[k | {s}] - mean[k])
                   for k in table if s not in k)
        rows[s] = {"added first": mean[frozenset([s])] - mean[none], "added last": mean[full] - mean[full - {s}],
                   "average of all orders": fair}
    d = pd.DataFrame(rows).T
    d["share of the gap"] = d["average of all orders"] / d["average of all orders"].sum()
    return d.sort_values("average of all orders", ascending=False)


def variants(data, gs):
    """How much the CCC end depends on the two settings that had to be assumed."""
    rows = {}
    for name, heat, turn_down in [("used here", CCC_HEAT, CCC_TURN_DOWN), ("heating moved within 12 hours", (13.8, 12), 4.2),
                                  ("heating moved within 8 hours", (13.8, 8), 4.2), ("no heating moved", (0, 24), 4.2),
                                  ("no demand turned down", CCC_HEAT, 0), ("neither", (0, 24), 0)]:
        rows[name] = {y: hours_short(simulate(x, gs, [], heat, turn_down), 1) for y, x in data.items()}
    return pd.DataFrame(rows).T


def daily(data, temperature):
    """Average demand by day, both ways, with the day's temperature."""
    out = []
    for y, x in data.items():
        d = x[["ccc_demand", "gs_demand"]].join(temperature.rename("temperature")).resample("D").mean().iloc[1:-1]
        out.append(d.assign(weather_year=y))
    return pd.concat(out)


def after_flexibility(x, gs):
    """Demand once each study's flexible demand has moved, for charts."""
    return pd.DataFrame({"CCC": shift(x["ccc_demand"], *CCC_HEAT),
                         "Grid Sim": shift(x["gs_demand"], gs.flexible, gs.flexible_hours)}, index=x.index)
