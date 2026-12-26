"""Test the CCC's cold-weather demand against heat pumps measured in real homes.

The question: keep the CCC's own yearly electricity for heating, but spread it across the days the way measured
heat pumps use it. How does demand change on cold days, and how many hours short does that make the grid?

Measured heat pumps
    Energy Systems Catapult (2024), Electrification of Heat Demonstration Project: Heat Pump Performance Cleansed
    Data: Daily Performance Dataset, 2020-2023. UK Data Service, SN 9210, https://doi.org/10.5255/UKDA-SN-9210-1
    Open Government Licence v3. Download the CSV by hand from
    https://datacatalogue.ukdataservice.ac.uk/studies/study/9210 and put the UKDA-9210-csv folder in
    data/raw/grid_2050/eoh/

Heating in offices and shops
    DESNZ, Energy Consumption in the UK (ECUK) 2026, end use and whole energy flow tables. Open Government Licence v3.
    https://www.gov.uk/government/statistics/energy-consumption-in-the-uk-2026
    Fetch with: python -m src.grid_2050.heating

Two traps in the trial file
* The energy columns are running meter totals, so a day's use is the change since the day before.
* Each meter reading is taken at the end of its day, so that change belongs with that day's temperature.
  The temperature column is different: it is the day's average.

Limits
* Volunteers' homes, 2020 to 2023, with one long cold spell (December 2022). Homes in 2050 should be better insulated.
* Only the spread between days is tested here. Within each day the CCC's own shape is kept and the extra is spread
  evenly: within_day.py tests that with the trial's half-hourly data.
* Offices and shops are assumed to use heat pumps exactly as homes do, hot water included, and their total is uncertain:
  SERVICES_TWH.
* The trial's temperature is the day's average at a local weather station, not the UK's, and buildings also respond
  to the day before. temperature_check() tests how much a mismatch with the UK would matter.
* All of the CCC's response to temperature is replaced, including any small part that isn't heating, such as cars.
"""
import time

import duckdb
import numpy as np
import openpyxl
import pandas as pd

from src.grid_2050.fetch import OUT, RAW, session

CSV = RAW / "eoh" / "UKDA-9210-csv" / "csv" / "eoh_cleaned_daily.csv"

# Heating in offices and shops in 2050, TWh of electricity. The CCC doesn't publish it: services_estimate() works out
# 19 and 42 from the CCC's totals and 45 from ECUK. Rounded here; the middle is a round number near the midpoint.
SERVICES_TWH = {"low": 20, "middle": 30, "high": 45}
KTOE = 0.01163          # TWh

ECUK = {
    "ECUK_2026_End_Use_tables.xlsx": "https://assets.publishing.service.gov.uk/media/6aac067444ec1aa417346c38/ECUK_2026_End_Use_tables.xlsx",
    "ECUK_2026_Whole_energy_flow_tables.xlsx": "https://assets.publishing.service.gov.uk/media/6ab3b07d997a4b2950ccedb8/ECUK_2026_Whole_energy_flow_tables.xlsx",
}

KNOTS = [1, 4, 7, 10, 13, 16, 19]       # degrees C at which the line can bend
WARM = 18.0


def ccc_electricity(sector, year=2050, scenario="Balanced Pathway", subsector="All"):
    """UK electricity (TWh) from the CCC's full dataset."""
    r = duckdb.sql(f"SELECT twh FROM '{(OUT / 'ccc_electricity.parquet').as_posix()}' WHERE sector = '{sector}' "
                   f"AND year = {year} AND scenario = '{scenario}' AND subsector = '{subsector}'").fetchall()
    if len(r) != 1:
        raise ValueError(f"{sector}, {subsector}, {year}, {scenario}: found {len(r)} rows")
    return r[0][0]


def homes_twh():
    """The CCC's electricity for heating homes in 2050, hot water included."""
    return sum(ccc_electricity("Residential buildings", subsector=s) for s in ("Heat in existing homes", "Heat in new homes"))


def losses():
    """Network losses: demand in the hourly results, 2012 weather, before electrolysis, over the CCC's yearly total."""
    hourly = duckdb.sql(f"SELECT sum(demand) / 1000 FROM '{(OUT / 'ccc_hourly.parquet').as_posix()}' "
                        "WHERE year = 2050 AND weather_year = 2012").fetchone()[0]
    total = duckdb.sql(f"SELECT sum(twh) FROM '{(OUT / 'ccc_electricity.parquet').as_posix()}' "
                       "WHERE year = 2050 AND scenario = 'Balanced Pathway' AND subsector = 'All'").fetchone()[0]
    return hourly / total


def ecuk_services():
    """Services energy in 2025 from ECUK, TWh: heating and catering fuel by type, and useful heat."""
    folder = RAW / "ecuk"
    book = openpyxl.load_workbook(folder / "ECUK_2026_End_Use_tables.xlsx", read_only=True, data_only=True)
    names, use = None, {}
    for row in book["Table U2"].iter_rows(values_only=True):
        if names is None:
            names = list(row) if "End use" in row else None
        elif str(row[names.index("Year")]) == "2025" and row[names.index("Sector")] == "Services":
            use[row[names.index("End use")]] = {n: float(v or 0) * KTOE for n, v in zip(names[3:], row[3:]) if n}
    book.close()
    book = openpyxl.load_workbook(folder / "ECUK_2026_Whole_energy_flow_tables.xlsx", read_only=True, data_only=True)
    useful = {str(r[1]): float(r[2]) * KTOE for r in book["Table W3"].iter_rows(values_only=True) if r and str(r[0]).startswith("Services")}
    book.close()
    return use, useful


def services_estimate(t):
    """Electricity for heating offices and shops in 2050, worked out three ways."""
    use, useful = ecuk_services()
    sector = "Non-residential buildings"
    total = ccc_electricity(sector)
    already = use["Space heating"]["Electricity"] + use["Water heating"]["Electricity"]
    catering = use["Cooking/catering"]["Natural gas"] + use["Cooking/catering"]["Oil"]     # assumed to go electric, unit for unit
    heat = useful["Heating"] + useful["Hot water"]
    return pd.Series({
        "CCC total, less other uses growing as in its baseline": total - (ccc_electricity(sector, 2050, "Baseline") - already) - catering,
        "CCC total, less other uses staying at today's level": total - (ccc_electricity(sector, 2025) - already) - catering,
        "Today's useful heat, from heat pumps as efficient as the trial's": heat / (t["heat"].sum() / t["electricity"].sum())})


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


def retime(data, daily, temperature, t, services=SERVICES_TWH["middle"], offset=0.0):
    """The CCC's demand with its heating spread across the days as in the trial.

    The heating total is the CCC's in 2012, its average year, and so is total demand that year. Colder years use more.
    offset is added to the UK's daily average before reading off the trial, in case the trial's thermometer differs.
    Returns the new data for staircase.simulate(), and the heating response in GW above a warm day.
    """
    home, ccc = fit(t["temperature"], t["electricity"]), fit(daily["temperature"], daily["ccc_demand"])
    days = temperature.resample("D").mean()
    y2012 = days[days.index.year == 2012]

    # how many trial homes would use the CCC's total for homes, plus the total for offices and shops
    homes = (homes_twh() + services) * 1e9 / home(y2012 + offset).sum()

    lost = losses()

    def response(x):        # GW above a warm day
        return (home(np.asarray(x) + offset) - home(WARM + offset)[0]) * homes / 24 / 1e6 * lost

    out = {}
    for y, x in data.items():
        d = days.reindex(x.index.normalize()).values
        out[y] = x.assign(ccc_demand=x["ccc_demand"].values - ccc(d) + response(d))
    level = (data[2012]["ccc_demand"].sum() - out[2012]["ccc_demand"].sum()) / len(out[2012])
    return {y: x.assign(ccc_demand=x["ccc_demand"] + level) for y, x in out.items()}, response


def temperature_check(data, daily, temperature, t, services=SERVICES_TWH["middle"]):
    """The demand response if the trial's thermometers read differently from the UK's daily average."""
    rows = {}
    for offset in (-2.0, -1.0, 0.0, 1.0, 2.0):
        r = retime(data, daily, temperature, t, services, offset)[1]
        rows[f"{offset:+.0f}C"] = {"3 to 12C": (r([3])[0] - r([12])[0]) / 9, "-5 to 3C": (r([-5])[0] - r([3])[0]) / 8}
    return pd.DataFrame(rows).T


def download():
    folder = RAW / "ecuk"
    folder.mkdir(parents=True, exist_ok=True)
    for name, url in ECUK.items():
        if (folder / name).exists():
            print(f"Already downloaded: {name}")
            continue
        r = session.get(url, timeout=300)
        r.raise_for_status()
        if r.content[:2] != b"PK":
            raise RuntimeError(f"{url} did not return a workbook")
        (folder / name).write_bytes(r.content)
        print(f"  saved {name} ({len(r.content) / 1e6:.1f} MB)")
        time.sleep(1)


if __name__ == "__main__":
    download()
