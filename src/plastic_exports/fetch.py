"""Fetch HMRC Overseas Trade Statistics for plastic waste (CN 3915xxxx).

Pulls every OTS row for commodity codes 39150000-39159999 from the
uktradeinfo OData API, plus the Commodity, Country and FlowType lookups,
and writes them to Parquet through DuckDB (no pyarrow needed).

Run from the repo root:
    python -m src.plastic_exports.fetch            # 2012-01 onwards
    python -m src.plastic_exports.fetch --start 201801

Outputs
    data/raw/plastic_exports/*.json      raw API responses (flattened lists)
    data/interim/plastic_exports/*.parquet
"""
import argparse
import json
import time
from pathlib import Path

import duckdb
import requests

API = "https://api.uktradeinfo.com"
CODE_LO, CODE_HI = 39150000, 39159999

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw" / "plastic_exports"
OUT = ROOT / "data" / "interim" / "plastic_exports"


def get_all(url, params=None):
    """Follow @odata.nextLink until the result set is exhausted."""
    rows = []
    session = requests.Session()
    session.headers["Accept"] = "application/json"
    while url:
        for attempt in range(4):
            try:
                r = session.get(url, params=params, timeout=120)
                r.raise_for_status()
                break
            except requests.RequestException as e:
                if attempt == 3:
                    raise
                wait = 5 * (attempt + 1)
                print(f"  retry in {wait}s after: {e}")
                time.sleep(wait)
        payload = r.json()
        rows.extend(payload.get("value", []))
        url = payload.get("@odata.nextLink")
        params = None  # nextLink already carries the query
        print(f"  {len(rows):,} rows so far")
    return rows


def save(name, rows):
    RAW.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    raw_path = RAW / f"{name}.json"
    raw_path.write_text(json.dumps(rows))
    pq_path = OUT / f"{name}.parquet"
    duckdb.sql(
        f"COPY (SELECT * FROM read_json_auto('{raw_path}')) "
        f"TO '{pq_path}' (FORMAT parquet)"
    )
    print(f"wrote {pq_path.relative_to(ROOT)} ({len(rows):,} rows)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", type=int, default=201201, help="first MonthId, YYYYMM")
    args = ap.parse_args()

    code_filter = f"CommodityId ge {CODE_LO} and CommodityId le {CODE_HI}"

    print("OTS rows for CN 3915...")
    ots = get_all(
        f"{API}/OTS",
        {"$filter": f"MonthId ge {args.start} and {code_filter}"},
    )
    save("ots_3915", ots)

    print("Commodity lookup...")
    save("commodity_3915", get_all(f"{API}/Commodity", {"$filter": code_filter}))

    print("Country lookup...")
    save("country", get_all(f"{API}/Country"))

    print("FlowType lookup...")
    save("flowtype", get_all(f"{API}/FlowType"))

    months = sorted({r["MonthId"] for r in ots})
    if months:
        print(f"OTS months covered: {months[0]} to {months[-1]}")


if __name__ == "__main__":
    main()
