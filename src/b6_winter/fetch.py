"""Fetch a whole winter of B6 turn-down data, day by day.

Follow-on to the grid constraints page (src/grid_constraints/fetch.py). The question:
across 1 Nov to 31 Mar, how often is the B6 constraint met by turning down gas north
of the boundary (e.g. Peterhead) rather than wind, and who pays whom?

Sources (no API keys):

* Elexon Insights Solution API (https://data.elexon.co.uk/bmrs/api/v1), per settlement day
  - BOALF    bid-offer acceptances (soFlag marks system actions)
  - DISPTAV  indicative accepted volumes, in four dataType rows per unit, period and side
             (all kept; tidy.py takes the larger of Original and Tagged, see there)
  - EBOCF    indicative cashflows (positive = NESO pays the unit, negative = unit pays NESO)
  - FUELHH   generation by fuel type (wind output for context)
  - MID      market index price (filter to APX later; N2EX reports zeros)
  - /reference/bmunits/all, refreshed once per run
  Attribution: "Contains BMRS data © Elexon Limited copyright and database right"

* NESO data portal (CKAN), NESO Open Data Licence, with --neso
  - day-ahead-constraint-flows-and-limits   B6 = constraint group SCOTEX
  - constraint-breakdown                    daily thermal constraint costs

Locations (Power Station Dictionary plus hand labels) are joined later in the notebook,
reusing data/interim/grid_constraints/psd_bmu_locations.parquet.

Run from the repo root:
    python -m src.b6_winter.fetch --start 2025-11-01 --end 2025-11-07   # test week
    python -m src.b6_winter.fetch --winter 2025                         # 1 Nov 2025 to 31 Mar 2026
    python -m src.b6_winter.fetch --winter 2025 --neso                  # plus NESO datasets
    python -m src.b6_winter.fetch --check --winter 2025                 # row counts, missing days
    python -m src.b6_winter.fetch --rebuild --winter 2025               # Parquet again from raw JSON, no API calls

Days already on disk are skipped, so an interrupted run can simply be restarted.
Use --refresh to fetch them again.

Outputs
    data/raw/b6_winter/<dataset>/<YYYY-MM-DD>.json.gz     raw responses
    data/interim/b6_winter/<dataset>/<YYYY-MM-DD>.parquet one file per day
    data/interim/b6_winter/bmunits.parquet, neso_*.parquet
Read a dataset back with read_parquet('data/interim/b6_winter/ebocf/*.parquet', union_by_name=true).
"""
import argparse
import gzip
import json
import time
from datetime import date, timedelta
from pathlib import Path

import duckdb
import requests

ELEXON = "https://data.elexon.co.uk/bmrs/api/v1"
NESO = "https://api.neso.energy/api/3/action"
NESO_DATASETS = ["day-ahead-constraint-flows-and-limits", "constraint-breakdown"]
DATASETS = ["boalf", "disptav", "ebocf", "fuelhh", "mid"]

EXCLUDE = {"disptav": "pairVolumes", "ebocf": "bidOfferPairCashflows"}
PAUSE = 0.5        # seconds between Elexon calls
NESO_PAUSE = 1.0   # NESO asks for at most one CKAN request per second

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw" / "b6_winter"
OUT = ROOT / "data" / "interim" / "b6_winter"

session = requests.Session()
session.headers["User-Agent"] = "davidbird.org b6-winter analysis"
calls = 0


def get(url, params=None, stream=False):
    """GET with polite retries; honours Retry-After on 429."""
    global calls
    for attempt in range(5):
        try:
            r = session.get(url, params=params, timeout=180, stream=stream)
            calls += 1
            if r.status_code == 429:
                wait = int(r.headers.get("Retry-After", 30))
                print(f"  429 rate limited, waiting {wait}s")
                time.sleep(wait)
                continue
            if 400 <= r.status_code < 500:
                # a bad request won't get better by retrying: show Elexon's message
                raise SystemExit(f"{r.status_code} for {r.url}\n{r.text[:500]}")
            r.raise_for_status()
            return r
        except requests.RequestException as e:
            if attempt == 4:
                raise
            wait = 5 * (attempt + 1)
            print(f"  retry in {wait}s after: {e}")
            time.sleep(wait)
    raise RuntimeError(f"gave up on {url}")


def elexon_rows(path, params=None):
    payload = get(f"{ELEXON}{path}", params).json()
    time.sleep(PAUSE)
    if isinstance(payload, dict):
        return payload.get("data", [])
    return payload


def days(start, end):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def winter(year):
    """Energy-industry winter starting in November of `year`."""
    return date(year, 11, 1), date(year + 1, 3, 31)


def day_path(name, d):
    return OUT / name / f"{d}.parquet"


def save_day(name, d, rows, where=None, exclude=None):
    """Gzipped raw JSON, then one Parquet file per day (via DuckDB, no pyarrow)."""
    if not rows:
        print(f"    {name}: no rows")
        return 0
    raw = RAW / name / f"{d}.json.gz"
    raw.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(raw, "wt") as f:
        json.dump(rows, f)
    return raw_to_parquet(name, d, where, exclude)


def raw_to_parquet(name, d, where=None, exclude=None):
    raw = RAW / name / f"{d}.json.gz"
    pq = day_path(name, d)
    pq.parent.mkdir(parents=True, exist_ok=True)
    filt = f"WHERE {where}" if where else ""
    cols = f"* EXCLUDE ({exclude})" if exclude else "*"
    duckdb.sql(
        f"COPY (SELECT {cols} FROM read_json_auto('{raw}', maximum_object_size=200000000) {filt}) "
        f"TO '{pq}' (FORMAT parquet)"
    )
    return duckdb.sql(f"SELECT count(*) FROM '{pq}'").fetchall()[0][0]


def fetch_day(d):
    nxt = d + timedelta(days=1)
    counts = {}

    # BOALF is queried by UTC time. Settlement days follow UK clock time, so after the
    # clocks change (29 Mar 2026) a day starts at 23:00Z the day before. Ask for a wider
    # window and keep acceptances whose settlementDate is this day.
    # BOALF rejects windows longer than 24 hours, so ask in two halves and drop
    # acceptances that appear in both.
    rows, seen = [], set()
    for lo, hi in ((f"{d - timedelta(days=1)}T22:00Z", f"{d}T12:00Z"),
                   (f"{d}T12:00Z", f"{nxt}T02:00Z")):
        for r in elexon_rows("/datasets/BOALF", {"from": lo, "to": hi}):
            key = json.dumps(r, sort_keys=True)
            if key not in seen and str(r.get("settlementDate", d))[:10] == str(d):
                seen.add(key)
                rows.append(r)
    counts["boalf"] = save_day("boalf", d, rows)

    for name, kind in (("disptav", "volumes"), ("ebocf", "cashflows")):
        rows = []
        for side in ("bid", "offer"):
            for row in elexon_rows(f"/balancing/settlement/indicative/{kind}/all/{side}/{d}"):
                row["side"] = side
                rows.append(row)
        # The per-pair structs change type from day to day (pair 6 is often all null),
        # which breaks reading many days at once, so Parquet keeps the totals only;
        # the pair detail stays in the raw JSON.
        counts[name] = save_day(name, d, rows, exclude=EXCLUDE[name])

    counts["fuelhh"] = save_day("fuelhh", d, elexon_rows(
        "/datasets/FUELHH", {"settlementDateFrom": str(d), "settlementDateTo": str(d)}))
    counts["mid"] = save_day("mid", d, elexon_rows(
        "/datasets/MID", {"from": f"{d}T00:00Z", "to": f"{nxt}T00:00Z"}))
    return counts


def fetch_elexon(start, end, refresh):
    OUT.mkdir(parents=True, exist_ok=True)
    print("BM unit reference list...")
    rows = elexon_rows("/reference/bmunits/all")
    RAW.mkdir(parents=True, exist_ok=True)
    raw = RAW / "bmunits.json"
    raw.write_text(json.dumps(rows))
    duckdb.sql(f"COPY (SELECT * FROM read_json_auto('{raw}')) TO '{OUT / 'bmunits.parquet'}' (FORMAT parquet)")
    print(f"  {len(rows):,} BM units")

    t0 = time.time()
    todo = [d for d in days(start, end)
            if refresh or not all(day_path(n, d).exists() for n in DATASETS)]
    print(f"{len(todo)} of {(end - start).days + 1} days to fetch")
    for i, d in enumerate(todo, 1):
        c = fetch_day(d)
        mins = (time.time() - t0) / 60
        print(f"  {d} ({i}/{len(todo)}, {mins:.1f} min): "
              + ", ".join(f"{k} {v:,}" for k, v in c.items()))
    print(f"Done: {calls} API calls in {(time.time() - t0) / 60:.1f} min")


def fetch_neso():
    """Download the CSV resources of each NESO dataset, one request a second."""
    for ds in NESO_DATASETS:
        print(f"NESO {ds}...")
        meta = get(f"{NESO}/datapackage_show", {"id": ds}).json()["result"]
        time.sleep(NESO_PAUSE)
        csvs = [r for r in meta["resources"] if str(r.get("path", "")).lower().endswith(".csv")]
        paths = []
        for res in csvs:
            dest = RAW / ds / res["path"].rsplit("/", 1)[-1]
            dest.parent.mkdir(parents=True, exist_ok=True)
            with get(res["path"], stream=True) as r, open(dest, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
            time.sleep(NESO_PAUSE)
            print(f"  {dest.name} ({dest.stat().st_size / 1e6:.1f} MB)")
            paths.append(dest)
        files = ", ".join(f"'{p}'" for p in paths)
        pq = OUT / f"neso_{ds.replace('-', '_')}.parquet"
        duckdb.sql(
            f"COPY (SELECT * FROM read_csv_auto([{files}], union_by_name=true, "
            f"filename=true, sample_size=-1)) TO '{pq}' (FORMAT parquet)"
        )
        n = duckdb.sql(f"SELECT count(*) FROM '{pq}'").fetchall()[0][0]
        print(f"  wrote {pq.relative_to(ROOT)} ({n:,} rows)")


def rebuild(start, end):
    """Parquet day files again from the raw JSON on disk, without calling the API."""
    for name in ("disptav", "ebocf"):
        n = 0
        for d in days(start, end):
            if (RAW / name / f"{d}.json.gz").exists():
                raw_to_parquet(name, d, exclude=EXCLUDE[name])
                n += 1
        print(f"{name}: rebuilt {n} days")


def check(start, end):
    """Rows per day and dataset, missing days, and DISPTAV/EBOCF sanity checks."""
    n_days = (end - start).days + 1
    for name in DATASETS:
        have = [d for d in days(start, end) if day_path(name, d).exists()]
        missing = n_days - len(have)
        if not have:
            print(f"{name}: no files")
            continue
        files = ", ".join(f"'{day_path(name, d)}'" for d in have)
        n = duckdb.sql(f"SELECT count(*) FROM read_parquet([{files}], union_by_name=true)").fetchall()[0][0]
        print(f"{name}: {len(have)}/{n_days} days, {n:,} rows, {n / len(have):,.0f} a day"
              + (f", {missing} missing" if missing else ""))
    # settlement periods per day should be 48 (46 or 50 on clock-change days)
    have = [d for d in days(start, end) if day_path("ebocf", d).exists()]
    if have:
        files = ", ".join(f"'{day_path('ebocf', d)}'" for d in have)
        print(duckdb.sql(f"""
            SELECT settlementDate, count(DISTINCT settlementPeriod) AS periods,
                   round(sum(CASE WHEN side = 'bid' THEN totalCashflow END) / 1e6, 2) AS bid_cash_gbp_m,
                   round(sum(CASE WHEN side = 'offer' THEN totalCashflow END) / 1e6, 2) AS offer_cash_gbp_m
            FROM read_parquet([{files}], union_by_name=true)
            GROUP BY 1 ORDER BY 1
        """))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--winter", type=int, help="start year, e.g. 2025 for 1 Nov 2025 to 31 Mar 2026")
    ap.add_argument("--start", help="first settlement date, YYYY-MM-DD")
    ap.add_argument("--end", help="last settlement date (default: same as start)")
    ap.add_argument("--refresh", action="store_true", help="fetch days already on disk again")
    ap.add_argument("--neso", action="store_true", help="also download the NESO datasets")
    ap.add_argument("--neso-only", action="store_true")
    ap.add_argument("--check", action="store_true", help="summarise what is on disk; no fetching")
    ap.add_argument("--rebuild", action="store_true", help="DISPTAV and EBOCF Parquet again from raw JSON")
    args = ap.parse_args()

    if args.winter:
        start, end = winter(args.winter)
    elif args.start:
        start = date.fromisoformat(args.start)
        end = date.fromisoformat(args.end) if args.end else start
    else:
        ap.error("give --winter or --start")

    # indicative data for yesterday may still be incomplete
    latest = date.today() - timedelta(days=2)
    if end > latest:
        print(f"Stopping at {latest}: later days are not complete yet")
        end = latest

    if args.rebuild:
        rebuild(start, end)
        return
    if args.check:
        check(start, end)
        return
    if not args.neso_only:
        fetch_elexon(start, end, args.refresh)
    if args.neso or args.neso_only:
        fetch_neso()


if __name__ == "__main__":
    main()
