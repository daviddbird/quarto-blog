"""Test the shape of heat pump demand within the day.

heating.py spreads the CCC's extra cold-weather heating evenly over each day. This asks when in the day measured
heat pumps use their extra electricity, and what that shape does to the hours short.

Measured heat pumps
    Energy Systems Catapult (2024), Electrification of Heat Demonstration Project: Heat Pump Performance Cleansed
    Data: 30-Minute Interval Dataset, 2020-2023. UK Data Service, SN 9209, https://doi.org/10.5255/UKDA-SN-9209-1
    Open Government Licence v3. Download the CSV by hand (426 MB, 2.3 GB unzipped) from
    https://datacatalogue.ukdataservice.ac.uk/studies/study/9209 and put the UKDA-9209-csv folder in
    data/raw/grid_2050/eoh/

Run from the repo root (under a minute):
    python -m src.grid_2050.within_day

Output
    data/interim/grid_2050/eoh_days_by_hour.parquet   one row per home and complete day: kWh in each UTC hour (h00 to
                                                      h23) and the day's average temperature. Homes with a boiler left out.

What to know about the file
* Times are UTC (daily use moves by an hour when the clocks change).
* Energy columns are running meter totals. A half-hour's use is the next reading less this one, and only when the next
  row is 30 minutes later and both have readings: across a gap the difference covers many hours.
* It doesn't say when in each half-hour the meter was read, so timing may be out by one half-hour.
  reshape(..., blur=True) tests that.
* Only days with all 48 half-hours are used, so every hour of the day comes from the same homes and days.

How the shape is used
    Each day's total demand stays exactly as in heating.retime(): only its timing changes. By default the trial's shape
    is applied to the heating added on top of the CCC's own. With whole=True, all of the CCC's hour-by-hour response to
    temperature is replaced by the trial's.

Cold or winter?
    The first version read the shape off temperature alone, so some of winter's own pattern counted as cold. The functions
    ending _with_season fit temperature and time of year together, hour by hour, to match more_years.retime_with_season().
    The first version is kept to show what changed.
"""
import duckdb
import numpy as np
import pandas as pd

from src.grid_2050 import heating as ht
from src.grid_2050 import more_years as my
from src.grid_2050 import staircase as st
from src.grid_2050.fetch import OUT, RAW
from src.grid_2050.model import hours_short

CSV = RAW / "eoh" / "UKDA-9209-csv" / "csv" / "eoh_cleaned_half_hourly.csv"
TIDY = OUT / "eoh_days_by_hour.parquet"

HOURS = [f"h{h:02d}" for h in range(24)]
MOST_KWH = 10                   # in a half-hour, one home: a guard only, the largest in the file is under 6
SHAPE_LIMITS = (-4.0, 10.0)     # C: the trial's shape is read between these, where it has data and heating to measure


def tidy():
    if not CSV.exists():
        raise FileNotFoundError(f"{CSV} not found: see the top of this file for the download")
    OUT.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute(f"""CREATE TEMP TABLE h AS
        SELECT Property_ID AS home, CAST("Timestamp" AS TIMESTAMP) AS t,
               TRY_CAST(Whole_System_Energy_Consumed AS DOUBLE) AS meter,
               TRY_CAST(External_Air_Temperature AS DOUBLE) AS temperature,
               TRY_CAST(Boiler_Energy_Output AS DOUBLE) IS NOT NULL AS boiler
        FROM read_csv('{CSV.as_posix()}', header = true, all_varchar = true)""")
    rows, homes, first, last = con.execute("SELECT count(*), count(DISTINCT home), min(t), max(t) FROM h").fetchone()
    with_boiler = con.execute("SELECT count(DISTINCT home) FROM h WHERE boiler").fetchone()[0]
    print(f"{rows:,} half-hours, {homes} homes, {first:%d %b %Y} to {last:%d %b %Y}; {with_boiler} homes left out (boiler)")

    con.execute("""CREATE TEMP TABLE e AS
        SELECT home, t, temperature,
               CASE WHEN lead(t) OVER w = t + INTERVAL 30 MINUTE THEN lead(meter) OVER w - meter END AS kwh
        FROM h WHERE home NOT IN (SELECT home FROM h WHERE boiler)
        WINDOW w AS (PARTITION BY home ORDER BY t)""")
    total, missing, negative, large = con.execute(f"""SELECT count(*), count(*) - count(kwh),
        count(*) FILTER (kwh < 0), count(*) FILTER (kwh > {MOST_KWH}) FROM e""").fetchone()
    print(f"Half-hourly changes: {100 * missing / total:.1f}% missing, {negative} negative, {large} over {MOST_KWH} kWh")

    by_hour = ", ".join(f"sum(kwh) FILTER (hour(t) = {h}) AS {name}" for h, name in enumerate(HOURS))
    con.execute(f"""COPY (
        SELECT home, CAST(t AS DATE) AS day, avg(temperature) AS temperature, {by_hour}
        FROM e GROUP BY 1, 2
        HAVING count(temperature) = 48 AND count(*) FILTER (kwh BETWEEN 0 AND {MOST_KWH}) = 48 AND sum(kwh) <= 100
        ORDER BY 1, 2) TO '{TIDY.as_posix()}' (FORMAT parquet)""")
    days, used = con.execute(f"SELECT count(*), count(DISTINCT home) FROM '{TIDY.as_posix()}'").fetchone()
    print(f"Saved {days:,} complete home-days from {used} homes to {TIDY.name}")
    con.close()


def load():
    """One row per home and complete day: kWh in each hour, the day's total (electricity) and its temperature."""
    d = duckdb.sql(f"SELECT * FROM '{TIDY.as_posix()}' ORDER BY home, day").df()
    d["day"] = pd.to_datetime(d["day"])
    return d.assign(electricity=d[HOURS].sum(axis=1))


def watts_by_hour(d, low, high):
    """Extra power per home in each hour of the day for each degree colder (on the day's average temperature)."""
    return pd.Series([24 * ht.watts_per_degree(d.assign(electricity=d[name]), low, high) for name in HOURS],
                     index=pd.Index(range(24), name="hour (UTC)"))


def shape(d, temperature, blur=False):
    """For each temperature, the heating in each hour over the day's average hour (24 numbers that average 1).

    Heating is use above a warm day's (ht.WARM), hour by hour. blur=True moves half of each hour's into the next,
    which is what a half-hour error in the meter times would do.
    """
    x = np.clip(np.asarray(temperature, dtype="float64"), *SHAPE_LIMITS)
    curves = [ht.fit(d["temperature"], d[name]) for name in HOURS]
    r = np.column_stack([f(x) - f(ht.WARM)[0] for f in curves])
    s = r / r.mean(axis=1, keepdims=True)
    return (s + np.roll(s, 1, axis=1)) / 2 if blur else s


def study_by_hour(data, daily, temperature, column):
    """A study's demand against the day's temperature, fitted separately for each hour, on the same days as `daily`."""
    hourly = []
    for y, x in data.items():
        days = daily.index[daily["weather_year"] == y]
        v = x.loc[x.index.normalize().isin(days), column]
        by_day = v.groupby([v.index.normalize(), v.index.hour]).mean().unstack()
        # the spring clock change leaves a day with an hour missing: take it from its neighbours, or that hour's fit fails
        hourly.append(by_day.interpolate(axis=1, limit_direction="both"))
    hourly = pd.concat(hourly)
    t = temperature.resample("D").mean().reindex(hourly.index)
    return [ht.fit(t, hourly[h]) for h in range(24)]


def reshape(data, cases, response, d, daily, temperature, whole=False, blur=False):
    """The demand from heating.retime() (`cases` and `response`), with the trial's shape within each day.

    data is the original, needed for the CCC's own response. Each day's total is unchanged.
    """
    days = temperature.resample("D").mean()
    ccc = ht.fit(daily["temperature"], daily["ccc_demand"])
    ccc_hours = study_by_hour(data, daily, temperature, "ccc_demand")
    out = {}
    for y, x in cases.items():
        t = days.reindex(x.index.normalize()).values
        hour, row = x.index.hour.values, np.arange(len(x))
        s = shape(d, t, blur)[row, hour]
        theirs = ccc(t) - ccc(ht.WARM)[0]
        if whole:
            by_hour = np.column_stack([f(t) - f(ht.WARM)[0] for f in ccc_hours])[row, hour]
            change = (s - 1) * response(t) - (by_hour - theirs)
        else:
            change = (s - 1) * (response(t) - theirs)
        if np.isnan(change).any():
            raise ValueError(f"{y}: {np.isnan(change).sum()} hours have no value")
        out[y] = x.assign(ccc_demand=x["ccc_demand"].values + change)
    return out


def response_by_hour(data, response, d, daily, temperature, low, high):
    """GW more for each degree colder, in each hour: both studies and the trial."""
    ends = np.array([low, high], dtype="float64")
    out = {}
    for name, column in (("CCC", "ccc_demand"), ("Grid Sim", "gs_demand")):
        out[name] = [(f(low)[0] - f(high)[0]) / (high - low) for f in study_by_hour(data, daily, temperature, column)]
    r = shape(d, ends) * response(ends)[:, None]
    out["Trial"] = (r[0] - r[1]) / (high - low)
    return pd.DataFrame(out, index=pd.Index(range(24), name="hour (UTC)"))


# ---------- with cold and time of year told apart ----------

def trial_hours(d):
    """For each hour of the day, what cold and time of year each add per home, kWh: two lists of 24 functions."""
    season = my.day_season(d["day"])
    fits = [my.split_fit(d["temperature"], season, d[name]) for name in HOURS]
    return [f[0] for f in fits], [f[1] for f in fits]


def study_hours(data, w, column):
    """The same for a study's demand, GW, with weekends and holidays allowed for."""
    cal, temperature, hourly = my.calendar(w), w["temp_recorded"].resample("D").mean(), []
    for x in data.values():
        v = x[column]
        by_day = v.groupby([v.index.normalize(), v.index.hour]).mean().unstack().iloc[1:-1]
        hourly.append(by_day.interpolate(axis=1, limit_direction="both"))       # the spring clock change, as above
    hourly = pd.concat(hourly).join(cal, how="inner")
    t = temperature.reindex(hourly.index)
    fits = [my.split_fit(t, hourly["season"], hourly[h], hourly[my.OFF].values) for h in range(24)]
    return [f[0] for f in fits], [f[1] for f in fits]


def _table(functions, x):
    return np.column_stack([f(x) for f in functions])


def shape_with_season(cold, temperature, blur=False):
    """shape(), from the response to cold alone. cold is the first list from trial_hours()."""
    r = _table(cold, np.clip(np.asarray(temperature, dtype="float64"), *SHAPE_LIMITS))
    s = r / r.mean(axis=1, keepdims=True)
    return (s + np.roll(s, 1, axis=1)) / 2 if blur else s


def reshape_with_season(data, w, trial, d, services=ht.SERVICES_TWH["middle"], swap_season=False, whole=False, blur=False):
    """more_years.retime_with_season(), with the trial's shape within each day. Each day's total is unchanged.
    (Clock-change days, 23 or 25 hours long in UTC, move by up to 5 GWh.)

    whole=False gives the trial's shape to the heating added for cold, and leaves the rest as it was.
    whole=True replaces all of the CCC's hour-by-hour response to cold, and to time of year too with swap_season.
    """
    even, _ = my.retime_with_season(data, w, trial, services, swap_season)
    r = my.responses(data, w, trial, services)
    (ccc_cold, _), (cold, _) = r["ccc"], r["trial"]
    home_cold, home_season = trial_hours(d)
    ccc_hours, ccc_seasons = study_hours(data, w, "ccc_demand") if whole else (None, None)
    # GW for each kWh an hour per home, so the trial's seasonal pattern is on the same scale as its response to cold
    scale = (cold([0.0])[0] / _table(home_cold, [0.0]).mean()) if whole and swap_season else None
    days, out = w["temp_recorded"].resample("D").mean(), {}

    def apart(functions, x, row, hour):         # each hour less its day's average
        v = _table(functions, x)
        return (v - v.mean(axis=1, keepdims=True))[row, hour]
    for y, x in even.items():
        day = x.index.normalize()
        t, hour, row = days.reindex(day).values, x.index.hour.values, np.arange(len(x))
        s = shape_with_season(home_cold, t, blur)[row, hour]
        if whole:
            change = (s - 1) * cold(t) - apart(ccc_hours, t, row, hour)
            if swap_season:
                change += scale * apart(home_season, my.day_season(day), row, hour) - apart(ccc_seasons, my.day_season(day), row, hour)
        else:
            change = (s - 1) * (cold(t) - ccc_cold(t))
        out[y] = x.assign(ccc_demand=x["ccc_demand"].values + change)
    return out


def response_by_hour_with_season(data, w, trial, d, low, high, services=ht.SERVICES_TWH["middle"]):
    """GW more for each degree colder in each hour, at the same time of year: both studies and the trial."""
    ends, out = np.array([low, high], dtype="float64"), {}
    for name, column in (("CCC", "ccc_demand"), ("Grid Sim", "gs_demand")):
        v = _table(study_hours(data, w, column)[0], ends)
        out[name] = (v[0] - v[1]) / (high - low)
    v = shape_with_season(trial_hours(d)[0], ends) * my.responses(data, w, trial, services)["trial"][0](ends)[:, None]
    out["Trial"] = (v[0] - v[1]) / (high - low)
    return pd.DataFrame(out, index=pd.Index(range(24), name="hour (UTC)"))


def season_test(data, gs, w, trial, d):
    """Hours short, average of the three years, and 1987's peak: spread evenly, then with the trial's shape."""
    others = {"CCC's other assumptions": [], "Grid Sim's other assumptions": ["imports", "wind", "storage", "plant"]}
    spell, rows = d["day"].between("2022-12-07", "2022-12-18"), {}

    def add(name, x):
        peak = x[1987]["ccc_demand"]
        rows[name] = {**{k: np.mean([hours_short(st.simulate(v, gs, steps), 1) for v in x.values()]) for k, steps in others.items()},
                      "1987 peak, GW": round(peak.max(), 1), "when (UTC)": peak.idxmax()}
    q = st.daily(data, w["temp_recorded"])
    even, response = ht.retime(data, q, w["temp_recorded"], trial)
    first = (data, even, response, d, q, w["temp_recorded"])
    add(("first version, middle", "spread evenly"), even)
    add(("first version, middle", "shape on the added heating"), reshape(*first))
    add(("first version, middle", "shape on the whole response"), reshape(*first, whole=True))
    for size, services in ht.SERVICES_TWH.items():
        for swap, label in ((False, "CCC's own season"), (True, "trial's season")):
            args = dict(services=services, swap_season=swap)
            add((f"{size}, {label}", "spread evenly"), my.retime_with_season(data, w, trial, **args)[0])
            add((f"{size}, {label}", "shape on the added heating"), reshape_with_season(data, w, trial, d, **args))
            add((f"{size}, {label}", "shape on the whole response"), reshape_with_season(data, w, trial, d, whole=True, **args))
    for label, part, blur in (("meters half an hour out", d, True), ("without 7-18 Dec 2022", d[~spell], False),
                              ("cold days only from 7-18 Dec 2022", d[spell | (d["temperature"] > 3)], False)):
        add(("middle, CCC's own season", f"shape on the added heating, {label}"), reshape_with_season(data, w, trial, part, blur=blur))
        add(("middle, CCC's own season", f"shape on the whole response, {label}"), reshape_with_season(data, w, trial, part, whole=True, blur=blur))
    return pd.DataFrame(rows).T.infer_objects()


if __name__ == "__main__":
    tidy()
