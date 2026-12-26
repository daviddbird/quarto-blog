"""Test the CCC's cold-weather demand against heat pumps measured in real homes.

The question: keep the CCC's own yearly electricity for heating, but spread it across the days the way measured
heat pumps use it. How does demand change on cold days, and how many hours short does that make the grid?

Measured heat pumps
    Energy Systems Catapult (2024), Electrification of Heat Demonstration Project: Heat Pump Performance Cleansed
    Data: Daily Performance Dataset, 2020-2023. UK Data Service, SN 9210, https://doi.org/10.5255/UKDA-SN-9210-1
    Open Government Licence v3. Download the CSV by hand from
    https://datacatalogue.ukdataservice.ac.uk/studies/study/9210 and put the UKDA-9210-csv folder in
    data/raw/grid_2050/eoh/

Two traps in that file
* The energy columns are running meter totals, so a day's use is the change since the day before.
* Each reading is taken at the end of its day, so that change belongs with that day's temperature.

Limits
* Volunteers' homes, 2020 to 2023, with one long cold spell (December 2022). Homes in 2050 should be better insulated.
* Only the spread between days is tested. Within each day the CCC's own shape is kept and the extra is spread evenly,
  which understates the evening peak.
* Offices and shops are assumed to respond to temperature as homes do, and their total is uncertain: SERVICES_TWH.
"""
import duckdb
import numpy as np
import pandas as pd

from src.grid_2050.fetch import RAW

CSV = RAW / "eoh" / "UKDA-9210-csv" / "csv" / "eoh_cleaned_daily.csv"

# CCC, The Seventh Carbon Budget, full dataset (February 2025), Subsector-level data, Balanced Pathway, UK, 2050,
# "Energy: gross demand electricity": heat in existing homes 108.8 TWh, heat in new homes 31.3 TWh. Includes hot water.
HOMES_TWH = 108.8 + 31.3
# Not published. In the same dataset the pathway uses 20.8 TWh more electricity in non-residential buildings than the
# baseline in 2050, while gas and oil fall by about 131 TWh. That is net of efficiency savings and includes catering.
SERVICES_TWH = {"low": 0, "middle": 20, "high": 40}
# The hourly results include network losses and the 692 TWh headline doesn't: average year, before electrolysis
LOSSES = 767.3 / 692.0

KNOTS = [1, 4, 7, 10, 13, 16, 19]       # degrees C at which the line can bend
WARM = 18.0


def trial():
    """One row per home and day: electricity and heat (kWh) with the day's outdoor temperature. Heat pumps alone."""
    d = duckdb.sql(f"""
        SELECT Property_ID AS home, strptime("Date", '%d/%m/%Y')::DATE AS day,
               TRY_CAST(Whole_System_Energy_Consumed AS DOUBLE) AS meter, TRY_CAST(Heat_Pump_Energy_Output AS DOUBLE) AS heat_meter,
               TRY_CAST(External_Air_Temperature AS DOUBLE) AS temperature, TRY_CAST(Boiler_Energy_Output AS DOUBLE) AS boiler
        FROM read_csv('{CSV.as_posix()}', header = true, all_varchar = true) ORDER BY home, day""").df()
    homes = d["home"].nunique()
    with_boiler = d.loc[d["boiler"].notna(), "home"].unique()
    by = d.groupby("home")
    next_day = (d["day"] - by["day"].shift(1)).dt.days == 1
    d["electricity"] = (d["meter"] - by["meter"].shift(1)).where(next_day)
    d["heat"] = (d["heat_meter"] - by["heat_meter"].shift(1)).where(next_day)
    changes = int(d["electricity"].notna().sum())
    good = d["electricity"].between(0, 100) & d["heat"].between(0, 300) & d["temperature"].notna() & ~d["home"].isin(with_boiler)
    out = d.loc[good, ["home", "day", "temperature", "electricity", "heat"]].reset_index(drop=True)
    out.attrs.update(homes=homes, with_boiler=len(with_boiler), changes=changes)
    return out


def by_temperature(t):
    band = pd.cut(t["temperature"], [-15, -6, -4, -2, 0, 2, 4, 6, 8, 10, 12, 14, 16, 18, 30])
    g = t.groupby(band, observed=True)
    out = g.agg(readings=("home", "size"), homes=("home", "nunique"), temperature=("temperature", "mean"),
                electricity=("electricity", "mean"), heat=("heat", "mean"))
    return out.assign(heat_per_unit=out["heat"] / out["electricity"])


def watts_per_degree(t, low, high):
    """Extra power per home for each degree colder, comparing each home only with itself."""
    x = t[t["temperature"].between(low, high)]
    x = x[x.groupby("home")["home"].transform("size") >= 5]
    a = x["temperature"] - x.groupby("home")["temperature"].transform("mean")
    b = x["electricity"] - x.groupby("home")["electricity"].transform("mean")
    return float(-(a * b).sum() / (a ** 2).sum() / 24 * 1000)


def _bends(temperature):
    t = np.minimum(np.asarray(temperature, dtype="float64"), KNOTS[-1])
    return np.column_stack([np.ones(len(t))] + [np.maximum(k - t, 0) for k in KNOTS])


def fit(temperature, value):
    """A line that can bend at each knot, straight below the lowest and flat above the highest."""
    c = np.linalg.lstsq(_bends(temperature), np.asarray(value, dtype="float64"), rcond=None)[0]
    return lambda t: _bends(np.atleast_1d(t)) @ c


def retime(data, daily, temperature, t, services=SERVICES_TWH["middle"]):
    """The CCC's demand with its heating spread across the days as in the trial.

    The heating total is the CCC's in 2012, its average year, and so is total demand that year. Colder years use more.
    Returns the new data for staircase.simulate(), and the heating response in GW above a warm day.
    """
    home, ccc = fit(t["temperature"], t["electricity"]), fit(daily["temperature"], daily["ccc_demand"])
    days = temperature.resample("D").mean()
    y2012 = days[days.index.year == 2012]

    def heating(x):         # kWh a day per trial home, above a warm day
        return home(x) - home(WARM)[0]

    homes = HOMES_TWH * 1e9 / home(y2012).sum()                  # how many trial homes would use the CCC's total
    shops = services * 1e9 / heating(y2012).sum()                # and the same for space heating in offices and shops

    def response(x):
        return heating(x) * (homes + shops) / 24 / 1e6 * LOSSES

    out = {}
    for y, x in data.items():
        d = days.reindex(x.index.normalize()).values
        out[y] = x.assign(ccc_demand=x["ccc_demand"].values - ccc(d) + response(d))
    level = (data[2012]["ccc_demand"].sum() - out[2012]["ccc_demand"].sum()) / len(out[2012])
    return {y: x.assign(ccc_demand=x["ccc_demand"] + level) for y, x in out.items()}, response
