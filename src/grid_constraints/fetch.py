"""Fetch GB grid constraint data for the B6 bottleneck project.

Two open sources, no API keys:

* Elexon Insights Solution API (https://data.elexon.co.uk/bmrs/api/v1)
  - FUELHH   half-hourly generation outturn by fuel type
  - BOALF    bid-offer acceptances (soFlag marks system/constraint actions)
  - DISPTAV  indicative accepted bid/offer volumes per BM unit and period
  - EBOCF    indicative bid/offer cashflows per BM unit and period
  - BM unit reference list (fuel type, lead party, GSP group)
  - SYSWARN  system warnings, incl. Electricity Margin Notices (from --warn-from)
  - MID      market index (wholesale) price, half-hourly
  - INDO     initial national demand outturn, half-hourly
  - BOD      submitted bid-offer prices, for a short list of units (--bod-only)
  Attribution: "Contains BMRS data © Elexon Limited copyright and database right"

* NESO data portal (CKAN API, https://api.neso.energy), NESO Open Data Licence
  - day-ahead-constraint-flows-and-limits   half-hourly boundary flow and limit
  - constraint-breakdown                    daily constraint costs/volumes by type
  - operational-transparency-forum-network-congestion-data   weekly boundary limits

* Power Station Dictionary (OSUKED, MIT licence, last updated May 2024)
  BM unit IDs mapped to plant names and coordinates, for the north/south of B6 split.

Run from the repo root:
    python -m src.grid_constraints.fetch                       # 2026-12-07 only
    python -m src.grid_constraints.fetch --start 2026-12-05 --end 2026-12-08
    python -m src.grid_constraints.fetch --skip-neso           # Elexon only
    python -m src.grid_constraints.fetch --psd-only            # Power Station Dictionary only
    python -m src.grid_constraints.fetch --bod-only            # bid-offer prices for BOD_UNITS
    python -m src.grid_constraints.fetch --context-only        # SYSWARN, MID and INDO only

Outputs
    data/raw/grid_constraints/            raw JSON and CSV as downloaded
    data/interim/grid_constraints/*.parquet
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

NESO_DATASETS = [
    "day-ahead-constraint-flows-and-limits",
    "constraint-breakdown",
    "operational-transparency-forum-network-congestion-data",
]

# Largest units on 7 Dec 2026, both sides of B6, gas and wind
BOD_UNITS = ["T_PEHE-1", "T_MOWEO-1", "T_MOWEO-2", "T_CRUA-2",
             "T_SHBA-2", "T_DIDCB6", "T_RYHPS-1", "T_SPLN-1"]

PSD = "https://raw.githubusercontent.com/OSUKED/Power-Station-Dictionary/shiro/data"
PSD_FILES = {
    "psd_ids": "dictionary/ids.csv",
    "psd_locations": "attribute_sources/plant-locations/plant-locations.csv",
}

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw" / "grid_constraints"
OUT = ROOT / "data" / "interim" / "grid_constraints"

session = requests.Session()
session.headers["User-Agent"] = "davidbird.org grid-constraints analysis"


def get(url, params=None, stream=False):
    """GET with a few polite retries."""
    for attempt in range(4):
        try:
            r = session.get(url, params=params, timeout=180, stream=stream)
            r.raise_for_status()
            return r
        except requests.RequestException as e:
            if attempt == 3:
                raise
            wait = 5 * (attempt + 1)
            print(f"  retry in {wait}s after: {e}")
            time.sleep(wait)


def elexon_rows(path, params=None):
    """Elexon endpoints return either {"data": [...]} or a bare list."""
    payload = get(f"{ELEXON}{path}", params).json()
    if isinstance(payload, dict):
        return payload.get("data", [])
    return payload


def days(start, end):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def save_json(name, rows):
    """Raw JSON to data/raw, Parquet (via DuckDB, no pyarrow) to data/interim."""
    RAW.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    if not rows:
        print(f"  {name}: no rows returned, nothing written")
        return
    raw_path = RAW / f"{name}.json"
    raw_path.write_text(json.dumps(rows))
    pq_path = OUT / f"{name}.parquet"
    duckdb.sql(
        f"COPY (SELECT * FROM read_json_auto('{raw_path}', maximum_object_size=200000000)) "
        f"TO '{pq_path}' (FORMAT parquet)"
    )
    print(f"  wrote {pq_path.relative_to(ROOT)} ({len(rows):,} rows)")


def fetch_elexon(start, end):
    tag = f"{start:%Y%m%d}_{end:%Y%m%d}"

    print("BM unit reference list...")
    save_json("bmunits", elexon_rows("/reference/bmunits/all"))

    print("FUELHH generation by fuel type...")
    save_json(
        f"fuelhh_{tag}",
        elexon_rows(
            "/datasets/FUELHH",
            {"settlementDateFrom": start.isoformat(), "settlementDateTo": end.isoformat()},
        ),
    )

    boalf, vols, cash = [], [], []
    for d in days(start, end):
        print(f"{d}: BOALF, DISPTAV and EBOCF...")
        boalf += elexon_rows(
            "/datasets/BOALF",
            {"from": f"{d}T00:00Z", "to": f"{d + timedelta(days=1)}T00:00Z"},
        )
        for side in ("bid", "offer"):
            for row in elexon_rows(f"/balancing/settlement/indicative/volumes/all/{side}/{d}"):
                row["side"] = side
                vols.append(row)
            for row in elexon_rows(f"/balancing/settlement/indicative/cashflows/all/{side}/{d}"):
                row["side"] = side
                cash.append(row)
        time.sleep(1)

    save_json(f"boalf_{tag}", boalf)
    save_json(f"disptav_{tag}", vols)
    save_json(f"ebocf_{tag}", cash)


def fetch_context(start, end, warn_from):
    """System warnings, wholesale price and demand outturn around the study days."""
    tag = f"{start:%Y%m%d}_{end:%Y%m%d}"
    day_after = end + timedelta(days=1)

    print(f"SYSWARN system warnings from {warn_from}...")
    save_json(
        f"syswarn_{warn_from:%Y%m%d}_{end:%Y%m%d}",
        elexon_rows(
            "/datasets/SYSWARN",
            {"publishDateTimeFrom": f"{warn_from}T00:00Z", "publishDateTimeTo": f"{day_after}T00:00Z"},
        ),
    )

    print("MID market index price...")
    save_json(
        f"mid_{tag}",
        elexon_rows("/datasets/MID", {"from": f"{start}T00:00Z", "to": f"{day_after}T00:00Z"}),
    )

    # INDO is filtered by publish time; outturn for the last periods of a day is
    # published shortly after midnight, so allow a few hours either side.
    print("INDO demand outturn...")
    save_json(
        f"indo_{tag}",
        elexon_rows(
            "/datasets/INDO",
            {"publishDateTimeFrom": f"{start - timedelta(days=1)}T22:00Z",
             "publishDateTimeTo": f"{day_after}T03:00Z"},
        ),
    )


def fetch_bod(start, end, units):
    """Submitted bid-offer pairs (prices in GBP/MWh) for a few units, one call per unit."""
    tag = f"{start:%Y%m%d}_{end:%Y%m%d}"
    rows = []
    for unit in units:
        got = elexon_rows(
            "/balancing/bid-offer",
            {"bmUnit": unit, "from": f"{start}T00:00Z", "to": f"{end + timedelta(days=1)}T00:00Z"},
        )
        print(f"  {unit}: {len(got):,} bid-offer rows")
        rows += got
        time.sleep(0.5)
    save_json(f"bod_{tag}", rows)


def fetch_neso():
    """Download every CSV resource in each NESO dataset (they are small to medium)."""
    RAW.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    for ds in NESO_DATASETS:
        print(f"NESO {ds}...")
        meta = get(f"{NESO}/datapackage_show", {"id": ds}).json()["result"]
        csvs = [r for r in meta["resources"] if str(r.get("path", "")).lower().endswith(".csv")]
        paths = []
        for res in csvs:
            fname = res["path"].rsplit("/", 1)[-1]
            dest = RAW / ds / fname
            dest.parent.mkdir(parents=True, exist_ok=True)
            with get(res["path"], stream=True) as r, open(dest, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
            print(f"  {fname} ({dest.stat().st_size / 1e6:.1f} MB)")
            paths.append(dest)
        if not paths:
            print("  no CSV resources found")
            continue
        # union_by_name copes with yearly files whose columns drift
        files = ", ".join(f"'{p}'" for p in paths)
        pq_path = OUT / f"neso_{ds.replace('-', '_')}.parquet"
        duckdb.sql(
            f"COPY (SELECT * FROM read_csv_auto([{files}], union_by_name=true, "
            f"filename=true, sample_size=-1)) TO '{pq_path}' (FORMAT parquet)"
        )
        n = duckdb.sql(f"SELECT count(*) FROM '{pq_path}'").fetchall()[0][0]
        print(f"  wrote {pq_path.relative_to(ROOT)} ({n:,} rows)")


def fetch_psd():
    """Power Station Dictionary: one row per BM unit with plant name and coordinates."""
    RAW.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    paths = {}
    for name, rel in PSD_FILES.items():
        dest = RAW / f"{name}.csv"
        dest.write_bytes(get(f"{PSD}/{rel}").content)
        paths[name] = dest
        print(f"  {dest.name} ({dest.stat().st_size / 1e3:.0f} KB)")
    pq_path = OUT / "psd_bmu_locations.parquet"
    duckdb.sql(f"""
        COPY (
            WITH units AS (
                SELECT trim(u.bmUnit) AS bmUnit, i.dictionary_id, i.name AS plant_name
                FROM read_csv_auto('{paths["psd_ids"]}', all_varchar=true) i,
                     unnest(string_split(i.sett_bmu_id, ',')) AS u(bmUnit)
                WHERE i.sett_bmu_id IS NOT NULL
            )
            SELECT units.*, try_cast(l.latitude AS DOUBLE) AS latitude,
                   try_cast(l.longitude AS DOUBLE) AS longitude
            FROM units
            LEFT JOIN read_csv_auto('{paths["psd_locations"]}', all_varchar=true) l
                   USING (dictionary_id)
        ) TO '{pq_path}' (FORMAT parquet)
    """)
    n = duckdb.sql(f"SELECT count(*) FROM '{pq_path}'").fetchall()[0][0]
    print(f"  wrote {pq_path.relative_to(ROOT)} ({n:,} BM units)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2026-12-07", help="first settlement date, YYYY-MM-DD")
    ap.add_argument("--end", default=None, help="last settlement date (default: same as start)")
    ap.add_argument("--skip-elexon", action="store_true")
    ap.add_argument("--skip-neso", action="store_true")
    ap.add_argument("--psd-only", action="store_true", help="only fetch the Power Station Dictionary")
    ap.add_argument("--bod-only", action="store_true", help="only fetch bid-offer prices for BOD_UNITS")
    ap.add_argument("--context-only", action="store_true", help="only fetch SYSWARN, MID and INDO")
    ap.add_argument("--warn-from", default="2026-11-01", help="first day for system warnings, YYYY-MM-DD")
    args = ap.parse_args()

    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end) if args.end else start

    warn_from = date.fromisoformat(args.warn_from)

    if args.context_only:
        fetch_context(start, end, warn_from)
        return

    if args.bod_only:
        print("Bid-offer data...")
        fetch_bod(start, end, BOD_UNITS)
        return

    print("Power Station Dictionary...")
    fetch_psd()
    if args.psd_only:
        return
    if not args.skip_elexon:
        fetch_elexon(start, end)
        fetch_bod(start, end, BOD_UNITS)
        fetch_context(start, end, warn_from)
    if not args.skip_neso:
        fetch_neso()


if __name__ == "__main__":
    main()
