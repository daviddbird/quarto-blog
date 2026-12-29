"""Settlement metering for wind farms (Elexon B1610), a second measure of wind output.

Two measures of GB wind are published, and each forecast belongs with one of them:

* WINDFOR goes with FUELHH: both cover wind farms with operational metering
  (https://bmrs.elexon.co.uk/wind-generation).
* NESO's incentive forecast goes with settlement metering of BM wind units, which is what
  NESO is assessed against (NESO Incentives Report, October 2026).

Comparing a forecast with the other measure mixes two different sets of wind farms.

Run from the repo root (155 days, one call a day; days on disk are skipped):
    python -m src.wind_shortfall.settlement

Outputs
    data/raw/wind_shortfall/b1610/<day>.json.gz         wind units only, as returned
    data/interim/wind_shortfall/settlement_wind.parquet settlementDate, settlementPeriod, bmUnit, mwh
"""
import gzip
import json
import time
from datetime import date, timedelta

import duckdb

from src.b6_winter import fetch as B

RAW = B.ROOT / "data" / "raw" / "wind_shortfall" / "b1610"
OUT = B.ROOT / "data" / "interim" / "wind_shortfall"
CLOCKS_FORWARD = {date(2026, 3, 29)}
SPANS = [(date(2026, 11, 24), date(2026, 11, 27)), (date(2025, 11, 1), date(2026, 3, 31))]


def wind_units():
    rows = duckdb.sql(f"SELECT DISTINCT elexonBmUnit FROM '{B.OUT}/bmunits.parquet' "
                      f"WHERE fuelType = 'WIND' AND elexonBmUnit IS NOT NULL ORDER BY 1").fetchall()
    return [r[0] for r in rows]


def main():
    RAW.mkdir(parents=True, exist_ok=True)
    units = wind_units()
    todo = [d for a, b in SPANS for d in B.days(a, b)]
    print(f"{len(units)} wind units, {len(todo)} days")
    t0, first = time.time(), True
    for i, d in enumerate(todo, 1):
        path = RAW / f"{d}.json.gz"
        if path.exists():
            continue
        # Date filters renamed by Elexon in November 2026. They are UTC times and include both ends,
        # so ask from 23:00 the day before (BST days start then) and keep this settlement day.
        # Without a period range the API returns only the first half-hour.
        rows = B.elexon_rows("/datasets/B1610/stream", {
            "settlementDateFrom": f"{d - timedelta(days=1)}T23:00Z", "settlementDateTo": f"{d}T23:30Z",
            "settlementPeriodFrom": 1, "settlementPeriodTo": 50, "bmUnit": units})
        rows = [r for r in rows if str(r["settlementDate"])[:10] == str(d) and r["bmUnit"] in set(units)]
        if not rows:
            raise SystemExit(f"{d}: no rows returned")
        periods = len({r["settlementPeriod"] for r in rows})
        expected = 46 if d in CLOCKS_FORWARD else 48
        if periods != expected:
            raise SystemExit(f"{d}: {periods} half-hours, expected {expected}. Nothing saved for this day.")
        if first:
            print(f"  columns: {', '.join(rows[0])}")
            first = False
        with gzip.open(path, "wt") as f:
            json.dump(rows, f)
        if i <= 4 or i % 20 == 0:
            print(f"  {d} ({i}/{len(todo)}, {(time.time() - t0) / 60:.1f} min): {len(rows):,} rows, {periods} periods, "
                  f"{sum(r['quantity'] for r in rows) / 1000:.1f} GWh")

    pq = OUT / "settlement_wind.parquet"
    duckdb.sql(f"""COPY (SELECT settlementDate::DATE AS settlementDate, settlementPeriod, bmUnit, quantity AS mwh
                         FROM read_json_auto('{RAW}/*.json.gz', union_by_name=true)) TO '{pq}' (FORMAT parquet)""")
    q = duckdb.sql(f"""SELECT count(*), count(DISTINCT (settlementDate, settlementPeriod, bmUnit)), count(DISTINCT settlementDate),
                              sum(mwh) FILTER (settlementDate >= DATE '2026-11-24') / 1000, sum(mwh) FILTER (settlementDate < DATE '2026-11-01') / 1e6
                       FROM '{pq}'""").fetchall()[0]
    print(f"{q[0]:,} rows ({q[0] - q[1]:,} repeated), {q[2]} days (expect {len(todo)})")
    print(f"24-27 Nov 2026: {q[3]:,.1f} GWh. Winter 2025-26: {q[4]:.2f} TWh")


if __name__ == "__main__":
    main()
