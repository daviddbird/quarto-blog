"""Fetch half-hourly electricity demand for the christmas-dinner project.

Sources: NESO data portal, NESO Open Data Licence, no API key
* historic-demand-data   one CSV per year from 2001, about 21 days in arrears
* daily-demand-update    start of last month to today, updated daily (fills the gap)

Run from the repo root:
    python -m src.christmas_dinner.fetch                  # everything
    python -m src.christmas_dinner.fetch --update-only    # latest weeks only
    python -m src.christmas_dinner.fetch --refresh        # download every year again

Yearly files already on disk are kept, apart from the two most recent.

Outputs
    data/raw/christmas_dinner/*.csv                       as downloaded
    data/interim/christmas_dinner/demand_hh.parquet       one row per half hour
"""
import argparse
import re
import time
from pathlib import Path

import duckdb
import pandas as pd
import requests

NESO = "https://api.neso.energy/api/3/action"
UPDATE = "demand_update"

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw" / "christmas_dinner"
OUT = ROOT / "data" / "interim" / "christmas_dinner"

DATE_FORMATS = ["%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%d-%b-%Y", "%d-%b-%y", "%d/%m/%Y"]
KEEP = ["nd", "tsd", "england_wales_demand", "embedded_wind_generation",
        "embedded_solar_generation", "embedded_solar_capacity"]

session = requests.Session()
session.headers["User-Agent"] = "davidbird.org christmas-dinner analysis"


def get(url, params=None):
    """GET with a few polite retries."""
    for attempt in range(4):
        try:
            r = session.get(url, params=params, timeout=300)
            r.raise_for_status()
            return r
        except requests.RequestException as e:
            if attempt == 3:
                raise
            wait = 5 * (attempt + 1)
            print(f"  retry in {wait}s after: {e}")
            time.sleep(wait)


def resources(dataset):
    result = get(f"{NESO}/datapackage_show", {"id": dataset}).json()["result"]
    return [(r.get("name") or "", r.get("path") or r.get("url") or "") for r in result["resources"]]


def download(refresh=False, update_only=False):
    RAW.mkdir(parents=True, exist_ok=True)
    if not update_only:
        years = {}
        for name, url in resources("historic-demand-data"):
            m = re.search(r"(20\d\d)", name) or re.search(r"_(20\d\d)\.csv", url)
            if m and url.lower().endswith(".csv"):
                years[int(m.group(1))] = url
        print(f"Yearly files listed: {sorted(years)}")
        for year in sorted(years):
            path = RAW / f"demand_{year}.csv"
            if path.exists() and not refresh and year < max(years) - 1:
                continue
            path.write_bytes(get(years[year]).content)
            print(f"  saved {path.name}")
            time.sleep(0.5)
    listed = resources("daily-demand-update")
    urls = [u for _, u in listed if u.lower().endswith("demanddataupdate.csv")]
    if urls:
        (RAW / f"{UPDATE}.csv").write_bytes(get(urls[0]).content)
        print(f"  saved {UPDATE}.csv")
    else:
        print(f"  demand update file not found; listed: {listed}")


def parse_dates(s, name):
    """One format per file; stop rather than guess."""
    for fmt in DATE_FORMATS:
        try:
            return pd.to_datetime(s.str.strip(), format=fmt)
        except ValueError:
            continue
    raise ValueError(f"{name}: unknown date format, for example {s.iloc[0]!r}")


def read(path):
    d = pd.read_csv(path, low_memory=False)
    d.columns = [c.strip().lower() for c in d.columns]
    missing = [c for c in KEEP if c not in d.columns]
    if "forecast_actual_indicator" in d.columns:
        d = d[d["forecast_actual_indicator"].astype(str).str.strip().str.upper() == "A"]
    out = pd.DataFrame({"date": parse_dates(d["settlement_date"].astype(str), path.name),
                        "period": d["settlement_period"].astype(int)})
    for c in KEEP:
        out[c] = pd.to_numeric(d[c], errors="coerce") if c in d.columns else float("nan")
    out["source"] = path.stem
    year = re.search(r"demand_(20\d\d)", path.stem)
    wrong = int((out["date"].dt.year != int(year.group(1))).sum()) if year else 0
    print(f"  {path.stem:<14} {len(out):>6,} rows  {out['date'].min():%Y-%m-%d} to {out['date'].max():%Y-%m-%d}"
          + (f"  missing columns: {missing}" if missing else "")
          + (f"  CHECK: {wrong} rows from another year" if wrong else ""))
    return out


def build():
    print("Reading files...")
    yearly = pd.concat([read(p) for p in sorted(RAW.glob("demand_20*.csv"))], ignore_index=True)
    frames = [yearly]
    if (RAW / f"{UPDATE}.csv").exists():
        extra = read(RAW / f"{UPDATE}.csv")
        frames.append(extra[extra["date"] > yearly["date"].max()])
    d = pd.concat(frames, ignore_index=True)

    print("\nChecks")
    print(f"  duplicate half hours: {int(d.duplicated(['date', 'period']).sum())} (first one kept)")
    d = d.drop_duplicates(["date", "period"])
    bad = d["nd"].isna() | (d["nd"] <= 0)
    print(f"  blank or zero demand: {int(bad.sum())} (removed)")
    d = d[~bad].sort_values(["date", "period"])
    n = d.groupby("date").size()
    print(f"  half hours per day: {n.value_counts().to_dict()}")
    gaps = pd.date_range(d["date"].min(), d["date"].max()).difference(n.index)
    print(f"  days missing altogether: {len(gaps)}")

    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "demand_hh.parquet"
    con = duckdb.connect()
    con.register("d", d)
    con.execute(f"COPY (SELECT * REPLACE (CAST(date AS DATE) AS date) FROM d) TO '{path}' (FORMAT parquet)")
    print(f"  wrote {path.relative_to(ROOT)} ({len(d):,} rows)")

    print("\nChristmas Day peaks (start of the half hour; embedded = NESO's small-scale estimates)")
    x = d[(d["date"].dt.month == 12) & (d["date"].dt.day == 25)]
    for date, g in x.groupby("date"):
        g = g.set_index("period")
        p = int(g["nd"].idxmax())
        solar = g.loc[p, "embedded_solar_generation"]
        print(f"  {date.year}  {(p - 1) // 2:02d}:{30 * ((p - 1) % 2):02d}  {g['nd'].max():>7,.0f} MW"
              f"  embedded solar then: {solar:,.0f} MW  ({len(g)} half hours)")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--update-only", action="store_true")
    p.add_argument("--refresh", action="store_true")
    args = p.parse_args()
    download(args.refresh, args.update_only)
    build()


if __name__ == "__main__":
    main()
