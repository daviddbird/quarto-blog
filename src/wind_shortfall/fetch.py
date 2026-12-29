"""Fetch the half-hourly data for the wind shortfall split, 24-27 November 2026.

Question: how much of the gap between forecast and metered wind was wind that didn't
blow, and how much was wind that was switched off?

Reuses src/b6_winter/fetch.py for the day files (BOALF, DISPTAV, EBOCF, FUELHH, MID),
which go to the same data/*/b6_winter folders. The winter page filters by date, so extra
days there don't change it, and the BM unit list is deliberately not refreshed.
Adds Elexon system prices (imbalance price and net imbalance volume).

Forecasts and metered wind come from data/interim/forecast_errors, already on disk.
Attribution: "Contains BMRS data (c) Elexon Limited copyright and database right"

Run from the repo root:
    python -m src.wind_shortfall.fetch
    python -m src.wind_shortfall.fetch --start 2026-11-24 --end 2026-11-27
"""
import argparse
import json
from datetime import date

import duckdb

from src.b6_winter import fetch as B

RAW = B.ROOT / "data" / "raw" / "wind_shortfall"
OUT = B.ROOT / "data" / "interim" / "wind_shortfall"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", type=date.fromisoformat, default=date(2026, 11, 24))
    ap.add_argument("--end", type=date.fromisoformat, default=date(2026, 11, 27))
    args = ap.parse_args()
    RAW.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)

    for d in B.days(args.start, args.end):
        if all(B.day_path(n, d).exists() for n in B.DATASETS):
            print(f"{d}: day files already on disk")
        else:
            print(f"{d}: " + ", ".join(f"{k} {v:,}" for k, v in B.fetch_day(d).items()))
        rows = B.elexon_rows(f"/balancing/settlement/system-prices/{d}")
        if not rows:
            print("    system prices: no rows")
            continue
        raw = RAW / f"system_prices_{d}.json"
        raw.write_text(json.dumps(rows))
        pq = OUT / f"system_prices_{d}.parquet"
        duckdb.sql(f"COPY (SELECT * FROM read_json_auto('{raw}')) TO '{pq}' (FORMAT parquet)")
        print(f"    system prices: {len(rows)} rows (expect 48); columns: {', '.join(rows[0])}")


if __name__ == "__main__":
    main()
