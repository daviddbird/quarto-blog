"""Fetch GB interconnector flows and context for the winter dunkelflaute page.

Elexon Insights Solution API (https://data.elexon.co.uk/bmrs/api/v1), no key:
  - FUELHH  half-hourly generation outturn by fuel type, including the ten
            interconnectors (INT*); positive = import into GB, negative = export
  - INDO    initial national demand outturn, half-hourly
  - MID     market index (wholesale) price, half-hourly
  Attribution: "Contains BMRS data © Elexon Limited copyright and database right"

NVE Magasinstatistikk (https://biapi.nve.no/magasinstatistikk), no key:
  - weekly reservoir filling since 1995 for Norway (omrType NO), bidding zones
    NO1-NO5 (omrType EL) and river areas, plus 20-year min/median/max by week

ENTSO-E Transparency Platform (https://web-api.tp.entsoe.eu/api), free token:
  - day-ahead prices [12.1.D] for FR, BE, NL, DE-LU, NO2, DK1
  - token read from ENTSOE_TOKEN in the environment or in .env (never printed)
  - NB: day-ahead prices are not on ENTSO-E's list of data free for re-use;
    check before publishing anything derived from them

The API refuses date ranges longer than 7 days (inclusive), so requests are
split into windows below that limit. Overlapping rows are removed on write.

Run from the repo root:
    python -m src.interconnectors.fetch                               # 2026-11-01 to 2026-12-18
    python -m src.interconnectors.fetch --end 2026-12-31              # extend later
    python -m src.interconnectors.fetch --start 2025-01-01 --end 2025-12-31 --fuelhh-only
    python -m src.interconnectors.fetch --nve-only                    # Norwegian reservoirs
    python -m src.interconnectors.fetch --entsoe-only                 # continental prices (token)

Outputs
    data/raw/interconnectors/            raw JSON as downloaded
    data/interim/interconnectors/*.parquet
"""
import argparse
import json
import os
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import duckdb
import requests

ELEXON = "https://data.elexon.co.uk/bmrs/api/v1"
NVE = "https://biapi.nve.no/magasinstatistikk/api/Magasinstatistikk"
ENTSOE = "https://web-api.tp.entsoe.eu/api"

# Bidding zones (EIC codes) for the continental ends of GB's links
ENTSOE_ZONES = {
    "FR": "10YFR-RTE------C",
    "BE": "10YBE----------2",
    "NL": "10YNL----------L",
    "DE_LU": "10Y1001A1001A82H",
    "NO2": "10YNO-2--------T",
    "DK1": "10YDK-1--------W",
}

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw" / "interconnectors"
OUT = ROOT / "data" / "interim" / "interconnectors"

session = requests.Session()
session.headers["User-Agent"] = "davidbird.org interconnectors analysis"


def get(url, params=None):
    """GET with a few polite retries; a 400 is a bad request, so fail at once."""
    for attempt in range(4):
        try:
            r = session.get(url, params=params, timeout=180)
            if r.status_code == 400:
                raise SystemExit(f"HTTP 400 for {url} {params}:\n{r.text[:500]}")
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


def windows(start, end, days):
    """Inclusive (first, last) date pairs, each spanning at most `days` days."""
    a = start
    while a <= end:
        b = min(a + timedelta(days=days - 1), end)
        yield a, b
        a = b + timedelta(days=1)


def save_json(name, rows):
    """Raw JSON to data/raw, de-duplicated Parquet (via DuckDB, no pyarrow) to data/interim."""
    RAW.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    if not rows:
        print(f"  {name}: no rows returned, nothing written")
        return
    raw_path = RAW / f"{name}.json"
    raw_path.write_text(json.dumps(rows))
    pq_path = OUT / f"{name}.parquet"
    duckdb.sql(
        f"COPY (SELECT DISTINCT * FROM read_json_auto('{raw_path}', maximum_object_size=500000000)) "
        f"TO '{pq_path}' (FORMAT parquet)"
    )
    n = duckdb.sql(f"SELECT count(*) FROM '{pq_path}'").fetchone()[0]
    print(f"  wrote {pq_path.relative_to(ROOT)} ({n:,} rows)")


def fetch_fuelhh(start, end, tag):
    rows = []
    for a, b in windows(start, end, 7):
        print(f"  FUELHH {a} to {b}")
        rows += elexon_rows(
            "/datasets/FUELHH",
            {"settlementDateFrom": a.isoformat(), "settlementDateTo": b.isoformat(), "format": "json"},
        )
        time.sleep(0.5)
    save_json(f"fuelhh_{tag}", rows)

    # Completeness: 48 periods x fuel types per day (46/50 on clock-change days)
    pq = OUT / f"fuelhh_{tag}.parquet"
    short = duckdb.sql(
        f"SELECT settlementDate, count(*) AS n FROM '{pq}' GROUP BY 1 "
        f"HAVING n <> (SELECT max(c) FROM (SELECT count(*) c FROM '{pq}' GROUP BY settlementDate)) "
        f"ORDER BY 1"
    ).fetchall()
    days_got = duckdb.sql(f"SELECT count(DISTINCT settlementDate) FROM '{pq}'").fetchone()[0]
    print(f"  FUELHH days: {days_got} of {(end - start).days + 1}; days with an unusual row count: {short or 'none'}")


def fetch_context(start, end, tag):
    print("MID market index price...")
    rows = []
    for a, b in windows(start, end, 6):  # from/to are datetimes; keep the span under 7 days
        rows += elexon_rows(
            "/datasets/MID",
            {"from": f"{a}T00:00Z", "to": f"{b + timedelta(days=1)}T00:00Z", "format": "json"},
        )
        time.sleep(0.5)
    save_json(f"mid_{tag}", rows)

    # INDO is filtered by publish time; outturn for the last periods of a day is
    # published shortly after midnight, so pad each window by a few hours.
    print("INDO demand outturn...")
    rows = []
    for a, b in windows(start, end, 5):
        rows += elexon_rows(
            "/datasets/INDO",
            {"publishDateTimeFrom": f"{a - timedelta(days=1)}T22:00Z",
             "publishDateTimeTo": f"{b + timedelta(days=1)}T03:00Z", "format": "json"},
        )
        time.sleep(0.5)
    save_json(f"indo_{tag}", rows)


def fetch_nve():
    """Weekly Norwegian reservoir filling, all years, plus 20-year min/median/max."""
    print("NVE reservoir statistics...")
    save_json("nve_reservoirs", get(f"{NVE}/HentOffentligData").json())
    save_json("nve_reservoirs_minmaxmedian", get(f"{NVE}/HentOffentligDataMinMaxMedian").json())


def entsoe_token():
    token = os.environ.get("ENTSOE_TOKEN")
    env = ROOT / ".env"
    if not token and env.exists():
        for line in env.read_text().splitlines():
            key, _, value = line.partition("=")
            if key.strip() == "ENTSOE_TOKEN":
                token = value.strip().strip('"').strip("'")
    if not token:
        raise SystemExit("No ENTSOE_TOKEN found in the environment or .env")
    return token


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _child(el, name):
    return next((c for c in el if _local(c.tag) == name), None)


STEP = {"PT15M": 15, "PT30M": 30, "PT60M": 60}


def parse_a44(xml_text, zone):
    """Day-ahead price XML to rows. Curve type A03 omits positions whose price
    repeats the previous one, so gaps are filled forward."""
    root = ET.fromstring(xml_text)
    if _local(root.tag) == "Acknowledgement_MarketDocument":
        reason = " ".join(e.text or "" for e in root.iter() if _local(e.tag) == "text")
        print(f"  {zone}: no data ({reason.strip()[:200]})")
        return []
    rows = []
    for n_ts, ts in enumerate(e for e in root.iter() if _local(e.tag) == "TimeSeries"):
        for period in (e for e in ts if _local(e.tag) == "Period"):
            interval = _child(period, "timeInterval")
            start = datetime.strptime(_child(interval, "start").text, "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc)
            end = datetime.strptime(_child(interval, "end").text, "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc)
            res = _child(period, "resolution").text
            step = timedelta(minutes=STEP[res])
            prices = {}
            for pt in (e for e in period if _local(e.tag) == "Point"):
                prices[int(_child(pt, "position").text)] = float(_child(pt, "price.amount").text)
            n = int((end - start) / step)
            last = None
            for pos in range(1, n + 1):
                last = prices.get(pos, last)
                if last is None:
                    continue
                rows.append({
                    "zone": zone, "series": n_ts, "resolution": res,
                    "startTime": (start + (pos - 1) * step).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "price_eur_mwh": last,
                })
    return rows


def fetch_entsoe(start, end, tag):
    """Day-ahead prices per zone. The token stays out of printed messages."""
    token = entsoe_token()
    rows = []
    for zone, eic in ENTSOE_ZONES.items():
        params = {
            "securityToken": token, "documentType": "A44",
            "in_Domain": eic, "out_Domain": eic,
            "periodStart": f"{start - timedelta(days=1):%Y%m%d}2300",
            "periodEnd": f"{end:%Y%m%d}2300",
        }
        for attempt in range(4):
            try:
                r = session.get(ENTSOE, params=params, timeout=180)
            except requests.RequestException as e:
                if attempt == 3:
                    raise SystemExit(f"  {zone}: request failed ({type(e).__name__})")
                time.sleep(5 * (attempt + 1))
                continue
            if r.status_code == 401:
                raise SystemExit("ENTSO-E refused the token (HTTP 401): check ENTSOE_TOKEN")
            if r.status_code in (429, 500, 502, 503) and attempt < 3:
                time.sleep(10 * (attempt + 1))
                continue
            break
        if r.status_code not in (200, 400):
            raise SystemExit(f"  {zone}: HTTP {r.status_code}")
        got = parse_a44(r.text, zone)
        print(f"  {zone}: {len(got):,} price points")
        rows += got
        time.sleep(1)
    save_json(f"entsoe_dayahead_{tag}", rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", type=date.fromisoformat, default=date(2026, 11, 1))
    ap.add_argument("--end", type=date.fromisoformat, default=date(2026, 12, 18))
    ap.add_argument("--fuelhh-only", action="store_true", help="skip MID and INDO")
    ap.add_argument("--nve-only", action="store_true", help="only fetch NVE reservoir statistics")
    ap.add_argument("--entsoe-only", action="store_true", help="only fetch ENTSO-E day-ahead prices")
    args = ap.parse_args()

    tag = f"{args.start:%Y%m%d}_{args.end:%Y%m%d}"
    if args.nve_only:
        fetch_nve()
        return
    if args.entsoe_only:
        print(f"ENTSO-E day-ahead prices, {args.start} to {args.end}...")
        fetch_entsoe(args.start, args.end, tag)
        return
    print(f"FUELHH generation by fuel type, {args.start} to {args.end}...")
    fetch_fuelhh(args.start, args.end, tag)
    if not args.fuelhh_only:
        fetch_context(args.start, args.end, tag)


if __name__ == "__main__":
    main()
