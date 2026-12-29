"""When Britain is short of power, are its neighbours cold and still too?

The two studies disagree about how much the cables would deliver in a shortage. This doesn't settle that: it only
compares the weather. The CCC's model (BID3) simulates European power systems in the same weather, so its imports already
allow for this. Whether a neighbour has power to spare also depends on its power stations, such as French nuclear
and Norwegian hydro, and on its own neighbours.

Source: Bloomfield and Brayshaw (2021), University of Reading, the file fetch.py downloads. Wind is for present and
proposed wind farms, weighted by location, with onshore and offshore counted equally. Temperature is weighted by population.

Run from the repo root (under a minute; page.py runs it if it hasn't been):
    python -m src.grid_2050.europe

Output
    data/interim/grid_2050/europe_weather.parquet    one row per hour, 1985-2020: wind (0 to 1) and temperature (C) by country

Cold means among the coldest quarter of that country's hours from November to March, and still means among its least
windy quarter. So each is judged against its own normal winter.
"""
import zipfile

import duckdb
import numpy as np
import pandas as pd

from src.grid_2050 import fetch
from src.grid_2050 import more_years as my
from src.grid_2050 import staircase as st

# Countries with cables to the UK, working or being built
NEIGHBOURS = {"NL": "Netherlands", "BE": "Belgium", "DE": "Germany", "DK": "Denmark", "NO": "Norway", "IE": "Ireland", "FR": "France"}
WINTER = [11, 12, 1, 2, 3]
FILES = {"onshore": "wp_onshore/NUTS_0_wp_ons_sim_1_historical_loc_weighted.nc", "offshore": "wp_offshore/NUTS_0_wp_ofs_sim_1_historical_loc_weighted.nc",
         "temperature": "t2m/NUTS_0_t2m_detrended_timeseries_historical_pop_weighted.nc"}
PARQUET = fetch.OUT / "europe_weather.parquet"


def tidy():
    out, names = {}, ["UK", *NEIGHBOURS]
    with zipfile.ZipFile(fetch.ZIP_PATH) as z:
        for kind, end in FILES.items():
            nc = fetch.open_nc(z, next(n for n in z.namelist() if n.endswith(end)))
            t = fetch.hours(nc)
            keep = np.asarray(t >= pd.Timestamp("1985-01-01"))
            if kind == "temperature":
                regions, levels, d = fetch.text(nc["NUTS_keys"][...]), fetch.text(nc["trend_levels"][...]), nc[fetch.data_name(nc)]
                axis = {k: d.shape.index(n) for k, n in (("level", len(levels)), ("region", len(regions)), ("time", len(t)))}
                recorded = next(i for i, v in enumerate(levels) if int(float(v)) == 0)       # as recorded, trend left in
            else:
                regions, d = fetch.by_region(nc)
            for c in names:
                if kind == "temperature":
                    pick = [slice(None)] * 3
                    pick[axis["level"]], pick[axis["region"]] = recorded, regions.index(c)
                    v = d[tuple(pick)]
                else:
                    v = d[regions.index(c)]
                out[f"{kind}_{c}"] = pd.Series(v[keep], index=t[keep])
    x = pd.DataFrame(out).rename_axis("time_utc")
    empty = [c for c in x if x[c].isna().all() or (not c.startswith("temp") and x[c].max() == 0)]
    print(f"  no data for: {', '.join(empty) or 'none'}")
    x = x.drop(columns=empty)
    if x.isna().any().any():
        raise ValueError("gaps in the European weather")
    fetch.save(x.reset_index(), "europe_weather")


def load():
    if not PARQUET.exists():
        tidy()
    return duckdb.sql(f"SELECT * FROM '{PARQUET.as_posix()}' ORDER BY time_utc").df().set_index("time_utc")


def short_hours(gs):
    """Grid Sim's demand unmet in each hour, 1985-2020."""
    u = pd.concat([pd.Series(st.simulate(x, gs, st.STEPS), index=x.index) for x in my.grid_sim_years().values()])
    return u[~u.index.duplicated()]


def cold_and_still(e, country, kinds=("onshore", "offshore"), share=0.25):
    winter = e.index.month.isin(WINTER)
    wind = e[[f"{k}_{country}" for k in kinds if f"{k}_{country}" in e]].mean(axis=1)
    cold = e[f"temperature_{country}"]
    return wind, cold, (wind < wind[winter].quantile(share)) & (cold < cold[winter].quantile(share))


def compare(e, unmet, **how):
    """Each country in a normal winter and in the hours when Grid Sim's Britain is short."""
    winter, short = e.index.month.isin(WINTER), unmet.reindex(e.index).fillna(0).values > 1e-6
    rows, both = {}, {}
    for c, name in {"UK": "UK", **NEIGHBOURS}.items():
        wind, cold, b = cold_and_still(e, c, **how)
        rows[name], both[name] = {
            "wind, winter": 100 * wind[winter].mean(), "wind, short": 100 * wind[short].mean(),
            "temperature, winter": cold[winter].mean(), "temperature, short": cold[short].mean(),
            "cold and still, winter": 100 * b[winter].mean(), "cold and still, short": 100 * b[short].mean()}, b
    n = pd.DataFrame(both).drop(columns="UK").sum(axis=1)
    count = {"none, short": 100 * (n[short] == 0).mean(), "none, winter": 100 * (n[winter] == 0).mean(),
             "four or more, short": 100 * (n[short] >= 4).mean(), "four or more, winter": 100 * (n[winter] >= 4).mean()}
    return pd.DataFrame(rows).T, count


if __name__ == "__main__":
    tidy()
