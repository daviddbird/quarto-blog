"""Fetch day-ahead forecasts and outturn for the forecast-errors project.

Is GB day-ahead forecast error growing? Open sources, no API keys:

* NESO data portal (CKAN API, https://api.neso.energy), NESO Open Data Licence
  - day-ahead-wind-forecast / historic_day_ahead_wind_forecasts
        national day-ahead wind forecast (the incentive forecast, made ~09:00 the
        day before), with transmission-connected wind capacity, Apr 2018 onwards
  - day-ahead-half-hourly-demand-forecast-performance
        half-hourly day-ahead national demand forecast with outturn and error,
        Apr 2021 onwards
  - 1-day-ahead-demand-forecast / historic_day_ahead_demand_forecasts
        day-ahead cardinal-point demand forecasts, 2018 onwards

* Elexon Insights Solution API (https://data.elexon.co.uk/bmrs/api/v1)
  - FUELHH fuelType=WIND   half-hourly metered wind outturn (7-day request limit)
  - WINDFOR                NESO wind forecast as published on BMRS, every publication
                           with its own publish time (7-day publish-time limit). Only
                           morning publications (07:00-11:59 UTC) are kept, to build a
                           clean day-ahead series and check the vintage of the NESO file.
  Attribution: "Contains BMRS data © Elexon Limited copyright and database right"

Constraint costs and volumes are reused from data/interim/grid_constraints/.

Run from the repo root:
    python -m src.forecast_errors.fetch                     # everything
    python -m src.forecast_errors.fetch --skip-elexon       # NESO files only
    python -m src.forecast_errors.fetch --skip-neso --start 2024-01-01
    python -m src.forecast_errors.fetch --windfor-only       # WINDFOR morning publications

FUELHH chunks already on disk are skipped, apart from the most recent one, so a
rerun only fetches what is new.

Outputs
    data/raw/forecast_errors/                 raw CSV and JSON chunks as downloaded
    data/interim/forecast_errors/*.parquet
"""
import argparse
import json
import time
from datetime import date, timedelta
from pathlib import Path

import duckdb
import requests

ELEXON = "https://data.elexon.co.uk/bmrs/api/v1"
NESO = "https://api.neso.energy/api/3/action"

# (dataset id, resource name, output name)
NESO_FILES = [
    ("day-ahead-wind-forecast", "historic_day_ahead_wind_forecasts", "neso_da_wind"),
    ("day-ahead-half-hourly-demand-forecast-performance",
     "day_ahead_half_hourly_demand_forecast_performance", "neso_da_demand_hh"),
    ("1-day-ahead-demand-forecast", "historic_day_ahead_demand_forecasts", "neso_da_demand_cp"),
]

FIRST_DAY = date(2018, 4, 1)   # NESO wind forecasts start 16 Apr 2018
CHUNK_DAYS = 7                 # FUELHH limit: 7 settlement days inclusive

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw" / "forecast_errors"
OUT = ROOT / "data" / "interim" / "forecast_errors"
FUELHH_DIR = RAW / "fuelhh_wind"
WINDFOR_DIR = RAW / "windfor_morning"
WINDFOR_HOURS = range(7, 12)   # publish hour (UTC) kept

session = requests.Session()
session.headers["User-Agent"] = "davidbird.org forecast-errors analysis"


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


def to_parquet(sql_source, name):
    OUT.mkdir(parents=True, exist_ok=True)
    pq_path = OUT / f"{name}.parquet"
    duckdb.sql(f"COPY (SELECT * FROM {sql_source}) TO '{pq_path}' (FORMAT parquet)")
    n = duckdb.sql(f"SELECT count(*) FROM '{pq_path}'").fetchone()[0]
    print(f"  wrote {pq_path.relative_to(ROOT)} ({n:,} rows)")


def fetch_neso():
    RAW.mkdir(parents=True, exist_ok=True)
    for ds, resource, name in NESO_FILES:
        print(f"NESO {ds} / {resource}...")
        meta = get(f"{NESO}/datapackage_show", {"id": ds}).json()["result"]
        match = [r for r in meta["resources"] if r.get("name") == resource]
        if not match:
            print(f"  resource {resource} not found; available: {[r.get('name') for r in meta['resources']]}")
            continue
        url = match[0]["path"]
        raw_path = RAW / f"{name}.csv"
        raw_path.write_bytes(get(url).content)
        print(f"  saved {raw_path.relative_to(ROOT)} from {url}")
        to_parquet(f"read_csv_auto('{raw_path}', header=true, sample_size=-1)", name)


def chunks(start, end):
    d = start
    while d <= end:
        yield d, min(d + timedelta(days=CHUNK_DAYS - 1), end)
        d += timedelta(days=CHUNK_DAYS)


def fetch_fuelhh_wind(start, end):
    FUELHH_DIR.mkdir(parents=True, exist_ok=True)
    spans = list(chunks(start, end))
    print(f"FUELHH WIND {start} to {end}: {len(spans)} chunks...")
    fetched = 0
    for i, (a, b) in enumerate(spans):
        path = FUELHH_DIR / f"fuelhh_wind_{a:%Y%m%d}.json"
        is_last = i == len(spans) - 1
        if path.exists() and not is_last:
            continue
        payload = get(f"{ELEXON}/datasets/FUELHH",
                      {"settlementDateFrom": a.isoformat(), "settlementDateTo": b.isoformat(),
                       "fuelType": "WIND"}).json()
        rows = payload.get("data", []) if isinstance(payload, dict) else payload
        path.write_text(json.dumps(rows))
        fetched += 1
        if fetched % 25 == 0:
            print(f"  ...{a} ({fetched} fetched)")
        time.sleep(0.3)
    print(f"  {fetched} chunks fetched, {len(spans) - fetched} already on disk")
    to_parquet(
        f"read_json_auto('{FUELHH_DIR}/fuelhh_wind_*.json', format='array', union_by_name=true)",
        "fuelhh_wind",
    )


def fetch_windfor(start, end):
    """WINDFOR morning publications, by publish date, 7 days per request."""
    WINDFOR_DIR.mkdir(parents=True, exist_ok=True)
    pub_start = start - timedelta(days=1)   # day-ahead publications for the first target day
    spans = list(chunks(pub_start, end))
    print(f"WINDFOR publications {pub_start} to {end}: {len(spans)} chunks...")
    fetched = 0
    for i, (a, b) in enumerate(spans):
        path = WINDFOR_DIR / f"windfor_{a:%Y%m%d}.json"
        if path.exists() and i != len(spans) - 1:
            continue
        # publish-time window is inclusive and limited to 7 days: a 00:00 .. b 23:59
        payload = get(f"{ELEXON}/datasets/WINDFOR",
                      {"publishDateTimeFrom": f"{a}T00:00Z", "publishDateTimeTo": f"{b}T23:59Z"}).json()
        rows = payload.get("data", []) if isinstance(payload, dict) else payload
        rows = [r for r in rows if int(r["publishTime"][11:13]) in WINDFOR_HOURS]
        path.write_text(json.dumps(rows))
        fetched += 1
        if fetched % 25 == 0:
            print(f"  ...{a} ({fetched} fetched)")
        time.sleep(0.3)
    print(f"  {fetched} chunks fetched, {len(spans) - fetched} already on disk")
    to_parquet(
        f"read_json_auto('{WINDFOR_DIR}/windfor_*.json', format='array', union_by_name=true)",
        "windfor_morning",
    )


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--start", type=date.fromisoformat, default=FIRST_DAY)
    p.add_argument("--end", type=date.fromisoformat, default=date.today() - timedelta(days=1))
    p.add_argument("--skip-neso", action="store_true")
    p.add_argument("--skip-elexon", action="store_true")
    p.add_argument("--windfor-only", action="store_true")
    args = p.parse_args()

    if args.windfor_only:
        fetch_windfor(args.start, args.end)
        return
    if not args.skip_neso:
        fetch_neso()
    if not args.skip_elexon:
        fetch_fuelhh_wind(args.start, args.end)
        fetch_windfor(args.start, args.end)


if __name__ == "__main__":
    main()
