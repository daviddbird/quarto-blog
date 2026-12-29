"""Fetch and tidy the Climate Change Committee's (CCC) published electricity results.

Source: CCC, The Seventh Carbon Budget (February 2025) and its methodology report (May 2025).
* Charts and data in the report: Figure 7.5.3 gives capacity and generation by technology, 2023 to 2050
* Full dataset: yearly electricity by sector and subsector
* Methodology report, accompanying data, electricity supply: hourly results from the BID3 model, for
  three weather years (1987, 2010 and 2012) and every fifth year from 2025 to 2050
Reuse: "The text of this document ... may be reproduced free of charge in any format or medium provided
that it is reproduced accurately and not in a misleading context", acknowledged as Climate Change
Committee copyright with the document title.

Run from the repo root (about 60 MB, then a few minutes to read the sheets):
    python -m src.grid_2050.ccc                 # download, then tidy
    python -m src.grid_2050.ccc --tidy-only     # tidy again without downloading

Outputs
    data/raw/grid_2050/ccc/*.xlsx                     as downloaded
    data/interim/grid_2050/ccc_hourly.parquet         one row per weather year, model year and hour, GW
    data/interim/grid_2050/ccc_electricity.parquet    yearly electricity (TWh) by sector and subsector, UK
    data/interim/grid_2050/ccc_mix.parquet            capacity (GW) and generation (TWh) by technology

What the hourly file means, from its Key sheet
* Everything is UK-wide. 2012 is the average weather year, 1987 the 1-in-20 year used to size the fleet,
  and 2010 the most adverse year, used for stress testing.
* Demand is met to within rounding, except in a few hours. unmet_gw is demand minus all supply.
* There is no curtailment column, so wind and solar are probably shown after any curtailment.
* Hours run 1 to 8,760 and the workbook doesn't say which clock they use. Compared with the Reading series
  they fit Central European clock time in all three weather years, with today's rule for summer time (last Sunday
  in March to last Sunday in October) even in 1987, when Europe's clocks really went back in September. Leap years
  keep 29 February and drop 31 December. time_utc converts to UTC and marks the start of the hour. One hour a year
  has no UTC time, because the clocks skip it in spring.
"""
import argparse
import time

import openpyxl
import pandas as pd

from src.grid_2050.fetch import OUT, RAW, save, session

UPLOADS = "https://www.theccc.org.uk/wp-content/uploads/2025"
FILES = {
    "charts": f"{UPLOADS}/02/The-Seventh-Carbon-Budget-Charts-and-data-in-the-report-v2.xlsx",
    "hourly": f"{UPLOADS}/05/The-Seventh-Carbon-Budget-methodology-accompanying-data-electricity-supply-hourly-results.xlsx",
    "method": f"{UPLOADS}/05/The-Seventh-Carbon-Budget-methodology-accompanying-data-v2-2025.xlsx",
    "dataset": f"{UPLOADS}/02/The-Seventh-Carbon-Budget-full-dataset.xlsx",
}
FOLDER = RAW / "ccc"

COLUMNS = {
    "Weather year": "weather_year", "Year": "year", "Hour": "hour",
    "Electricity demand with electrolysis": "demand_all", "Electricity for electrolysis": "electrolysis",
    "Electricity demand without electrolysis": "demand", "Demand for flexible EV charging": "ev_flexible",
    "Onshore wind": "wind_onshore", "Solar PV": "solar", "Offshore wind": "wind_offshore",
    "Net electricity out of storage": "storage", "Nuclear, biomass, and biomass with CCS": "nuclear_biomass",
    "CCGT": "ccgt", "GT": "gt", "Low-carbon dispatchable": "low_carbon_backup", "Hydro": "hydro",
    "Other": "other", "Heat flex": "heat_flex", "DSR": "dsr", "Net imports": "imports",
}
SUPPLY = ["wind_onshore", "solar", "wind_offshore", "storage", "nuclear_biomass", "ccgt", "gt",
          "low_carbon_backup", "hydro", "other", "heat_flex", "dsr", "imports"]


def path(key):
    return FOLDER / FILES[key].rsplit("/", 1)[1]


def download():
    FOLDER.mkdir(parents=True, exist_ok=True)
    for key, url in FILES.items():
        if path(key).exists():
            print(f"Already downloaded: {path(key).name}")
            continue
        r = session.get(url, timeout=300)
        r.raise_for_status()
        if r.content[:2] != b"PK":
            raise RuntimeError(f"{url} did not return a workbook")
        path(key).write_bytes(r.content)
        print(f"  saved {path(key).name} ({len(r.content) / 1e6:.1f} MB)")
        time.sleep(1)


def read_hourly():
    book = openpyxl.load_workbook(path("hourly"), read_only=True, data_only=True)
    where, rows = None, []
    for row in book["Data"].iter_rows(values_only=True):
        if where is None:
            names = [str(v).strip() if v is not None else "" for v in row]
            if "Weather year" in names:
                missing = [c for c in COLUMNS if c not in names]
                if missing:
                    raise ValueError(f"columns not found: {missing}")
                where = [names.index(c) for c in COLUMNS]
            continue
        if len(row) <= where[0] or row[where[0]] is None:
            break       # the sheet carries on, empty, to Excel's last row
        rows.append([row[i] for i in where])
    book.close()
    if where is None:
        raise ValueError("header row not found in the Data sheet")
    d = pd.DataFrame(rows, columns=list(COLUMNS.values())).apply(pd.to_numeric)
    d[["weather_year", "year", "hour"]] = d[["weather_year", "year", "hour"]].astype(int)
    d["unmet_gw"] = d["demand_all"] - d[SUPPLY].sum(axis=1)
    d.insert(3, "time_utc", times(d))
    return d


def clock(year):
    """UTC start of each of the 8,760 hours, which are on Central European clock time."""
    t = pd.date_range(f"{year}-01-01", periods=8760, freq="h")

    def last_sunday(month):
        end = pd.Timestamp(year, month, 31)
        return end - pd.Timedelta(days=(end.dayofweek + 1) % 7)

    spring, autumn = last_sunday(3) + pd.Timedelta(hours=2), last_sunday(10) + pd.Timedelta(hours=3)
    summer = (t >= spring) & (t < autumn)       # in autumn the file has one of the two repeated hours: take the first
    utc = pd.Series(t - pd.to_timedelta(1 + summer.astype(int), unit="h"))
    return pd.DatetimeIndex(utc.where(t != spring))


def times(d):
    clocks = {y: clock(y) for y in d["weather_year"].unique()}
    return pd.to_datetime([clocks[y][h - 1] for y, h in zip(d["weather_year"], d["hour"])])


def read_mix():
    book = openpyxl.load_workbook(path("charts"), read_only=True, data_only=True)
    out, measure, years = [], None, None
    for row in book["7.5.3"].iter_rows(values_only=True):
        v = [x for x in row if x is not None and x != ""]
        if not v:
            continue
        if v[0] in ("Capacity mix", "Generation mix"):
            measure = {"Capacity mix": "capacity_gw", "Generation mix": "generation_twh"}[v[0]]
            years = [int(y) for y in v[1:]]
        elif years and len(v) == len(years) + 1 and all(isinstance(x, (int, float)) for x in v[1:]):
            out += [{"measure": measure, "technology": v[0], "year": y, "value": float(x)} for y, x in zip(years, v[1:])]
    book.close()
    return pd.DataFrame(out).pivot_table(index=["technology", "year"], columns="measure", values="value").reset_index()


def read_electricity():
    """Yearly electricity by sector and subsector: pathway and baseline, UK."""
    book, out = openpyxl.load_workbook(path("dataset"), read_only=True, data_only=True), []
    for sheet in ("Sector-level data", "Subsector-level data"):
        names = None
        for row in book[sheet].iter_rows(values_only=True):
            if names is None:
                if "scenario" in row:
                    names = {n: i for i, n in enumerate(row) if n}
                continue
            if row[names["country"]] == "United Kingdom" and row[names["variable"]] == "Energy: gross demand electricity":
                out.append({"scenario": row[names["scenario"]], "sector": row[names["sector"]],
                            "subsector": row[names["subsector"]] if "subsector" in names else "All",
                            "year": int(row[names["year"]]), "twh": float(row[names["value"]] or 0)})
        if names is None:
            raise ValueError(f"header row not found in {sheet}")
    book.close()
    return pd.DataFrame(out)


def tidy():
    OUT.mkdir(parents=True, exist_ok=True)
    print("Reading the hourly results (a minute or so)...")
    h, mix = read_hourly(), read_mix()
    counts = h.groupby(["weather_year", "year"]).size()
    print(f"  weather years {sorted(set(h['weather_year'].tolist()))}, model years {sorted(set(h['year'].tolist()))}, "
          f"hours in each: {sorted(set(counts.tolist()))}, blanks: {int(h.drop(columns='time_utc').isna().sum().sum())}")
    short = h[h["unmet_gw"] > 0.05].groupby(["weather_year", "year"])["unmet_gw"].agg(["size", "sum", "max"])
    print("  hours with demand unmet:")
    print(short.rename(columns={"size": "hours", "sum": "GWh", "max": "largest GW"}).round(1).to_string())
    print("Saving...")
    save(h, "ccc_hourly")
    save(mix, "ccc_mix")
    e = read_electricity()
    save(e, "ccc_electricity")
    now = e[(e["scenario"] == "Balanced Pathway") & (e["year"] == 2050)]
    print(f"  2050 electricity: all sectors {now[now['subsector'] == 'All']['twh'].sum():.1f} TWh")
    print(now[now["sector"].str.contains("buildings")].groupby(["sector", "subsector"])["twh"].sum().round(1).to_string())


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--tidy-only", action="store_true", help="use the workbooks already downloaded")
    if not p.parse_args().tidy_only:
        download()
    tidy()


if __name__ == "__main__":
    main()
