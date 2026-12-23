"""Shared calculations for the christmas-dinner page.

Reads data/interim/christmas_dinner/demand_hh.parquet (from fetch.py). Two measures, in MW:
    recorded   National Demand (ND): demand met by the transmission system
    adjusted   recorded, plus NESO's estimates of small-scale (embedded) solar and wind.
               Estimates start in 2007 (wind) and 2009 (solar); before that the two are equal.

Half hours are numbered 1 to 48 in local clock time; number 1 starts at midnight.
Clock-change days (46 or 50 half hours) and part days are left out.
"""
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DEMAND = ROOT / "data" / "interim" / "christmas_dinner" / "demand_hh.parquet"
EARLY = 30          # last half hour that starts before 15:00


def load():
    d = duckdb.sql(f"SELECT * FROM '{DEMAND}'").df()
    d["date"] = pd.to_datetime(d["date"])
    d["recorded"] = d["nd"].astype(float)
    d["adjusted"] = (d["nd"] + d["embedded_solar_generation"].fillna(0)
                     + d["embedded_wind_generation"].fillna(0)).astype(float)
    return d[d.groupby("date")["period"].transform("size") == 48]


def matrix(d, measure):
    """One row per day, one column per half hour."""
    m = d.pivot(index="date", columns="period", values=measure)
    assert not m.isna().any().any()
    return m


def is_christmas(index):
    return (index.month == 12) & (index.day == 25)


def clock(period):
    """Start of a half hour, e.g. 26 -> 12:30."""
    return f"{(int(period) - 1) // 2:02d}:{30 * ((int(period) - 1) % 2):02d}"


def hhmm(hours):
    m = int(round(hours * 60))
    return f"{m // 60}:{m % 60:02d}"


def fine_peak(day, either_side=2):
    """Peak time in hours, finer than a half hour: the top of a parabola fitted to the
    half hours centred on the highest one (five by default), each placed at its midpoint.
    The top can't move more than 30 minutes from the middle of the highest half hour."""
    p = int(day.idxmax())
    window = [q for q in range(p - either_side, p + either_side + 1) if 1 <= q <= 48]
    x = np.array([(q - 1) / 2 + 0.25 for q in window])
    centre = (p - 1) / 2 + 0.25
    a, b, _ = np.polyfit(x - centre, day.loc[window].to_numpy(), 2)
    assert a < 0
    return float(centre + np.clip(-b / (2 * a), -0.5, 0.5))


def twins(m):
    """For each Christmas, how far every other day that year is from it in shape: each day is
    divided by its own average, and the gap is the root mean square difference. Also gives the
    median gap for 1 to 20 December and for Saturdays in June to August."""
    shape = m.div(m.mean(axis=1), axis=0)
    xmas = is_christmas(shape.index)
    out = []
    for day in shape.index[xmas]:
        others = shape[(shape.index.year == day.year) & ~xmas]
        gap = np.sqrt(((others - shape.loc[day]) ** 2).mean(axis=1)).sort_values()
        dec = gap[(gap.index.month == 12) & (gap.index.day <= 20)]
        sat = gap[gap.index.month.isin([6, 7, 8]) & (gap.index.dayofweek == 5)]
        out.append({"year": day.year, "twin": gap.index[0], "gap": gap.iloc[0],
                    "december_gap": dec.median(), "summer_saturday_gap": sat.median(), "ranked": list(gap.index[:5])})
    return pd.DataFrame(out).set_index("year")
