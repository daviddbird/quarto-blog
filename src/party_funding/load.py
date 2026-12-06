#!/usr/bin/env python3
"""
Phase 1: ingest UK Electoral Commission donations.

The CSV endpoint ignores date-filter parameters and returns the full dataset
in one response (about 92.7k rows as of 2026-11-29), so this script makes a
single request rather than pulling in date chunks.

What it does
  1. Downloads the full donations CSV once and saves it untouched in a dated
     snapshot folder, with a manifest.json (row count, date range, SHA-256).
  2. Writes raw_donations.parquet (all columns as text, plus snapshot_date)
     for later cleaning. Typing and de-duplication belong in Phase 2.

Run from the repo root:
  python src/party_funding/load.py
  python src/party_funding/load.py --refresh      # re-download today's snapshot
  python src/party_funding/load.py --skip-load    # download only

Requires: requests, duckdb
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import duckdb
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------
BASE_URL = "https://search.electoralcommission.org.uk/api/csv/Donations"
DATE_FMT = "%d/%m/%Y"
DATE_COLUMN = "AcceptedDate"
EXPECTED_HEADER_FIELD = "ECRef"
USER_AGENT = "party-funding-analysis/0.2 (personal research project)"

# If the row count lands exactly on one of these, the server may be capping results.
SUSPICIOUS_COUNTS = {50, 100, 250, 500, 1000, 5000, 10000, 50000, 100000}


def request_params() -> dict[str, str]:
    # Same parameters as the public R wrapper (infoDemocracy/RinfoDemocracy).
    return {
        "sort": DATE_COLUMN,
        "order": "desc",
        "prePoll": "true",
        "postPoll": "true",
    }


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------
def make_session() -> requests.Session:
    s = requests.Session()
    retry = Retry(
        total=5,
        backoff_factor=2,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
    )
    s.mount("https://", HTTPAdapter(max_retries=retry))
    s.mount("http://", HTTPAdapter(max_retries=retry))
    s.headers["User-Agent"] = USER_AGENT
    return s


def fetch_all(session: requests.Session, base_url: str) -> bytes:
    resp = session.get(base_url, params=request_params(), timeout=(30, 900))
    resp.raise_for_status()
    body = resp.content
    head = body[:2000].decode("utf-8-sig", errors="replace")
    if "<html" in head.lower() or EXPECTED_HEADER_FIELD not in head:
        raise RuntimeError(
            "Response does not look like the expected CSV "
            f"(first 200 chars: {head[:200]!r}). The endpoint may have changed."
        )
    return body


# --------------------------------------------------------------------------
# Checks
# --------------------------------------------------------------------------
def summarise(body: bytes) -> dict:
    reader = csv.reader(io.StringIO(body.decode("utf-8-sig")))
    header = next(reader)
    if DATE_COLUMN not in header:
        raise RuntimeError(f"Column {DATE_COLUMN!r} not in header: {header}")
    idx = header.index(DATE_COLUMN)

    rows = null_dates = unparsed_dates = 0
    first = last = None
    for r in reader:
        rows += 1
        raw = r[idx].strip() if idx < len(r) else ""
        if not raw:
            null_dates += 1
            continue
        try:
            d = datetime.strptime(raw, DATE_FMT).date()
        except ValueError:
            unparsed_dates += 1
            continue
        if first is None or d < first:
            first = d
        if last is None or d > last:
            last = d

    if rows in SUSPICIOUS_COUNTS:
        print(
            f"WARNING: {rows} rows is a suspiciously round number; "
            "the server may be capping results.",
            file=sys.stderr,
        )
    return {
        "rows": rows,
        "columns": header,
        "first_accepted": first.isoformat() if first else None,
        "last_accepted": last.isoformat() if last else None,
        "null_dates": null_dates,
        "unparsed_dates": unparsed_dates,
    }


# --------------------------------------------------------------------------
# Pull and load
# --------------------------------------------------------------------------
def pull(args, session: requests.Session) -> Path:
    snapshot = args.snapshot or date.today().isoformat()
    snap_dir = Path(args.raw_dir) / snapshot
    snap_dir.mkdir(parents=True, exist_ok=True)
    csv_path = snap_dir / "donations_all.csv"

    if csv_path.exists() and not args.refresh:
        print(f"{csv_path} already exists, skipping download (use --refresh to redo)")
        return csv_path

    print(f"Downloading {args.base_url} ...")
    body = fetch_all(session, args.base_url)
    info = summarise(body)
    csv_path.write_bytes(body)

    manifest = {
        "snapshot": snapshot,
        "url": args.base_url,
        "params": request_params(),
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "sha256": hashlib.sha256(body).hexdigest(),
        "bytes": len(body),
        **info,
    }
    (snap_dir / "manifest.json").write_text(json.dumps(manifest, indent=2))

    print(
        f"Saved {info['rows']} rows ({len(body) / 1e6:.1f} MB) to {csv_path}\n"
        f"AcceptedDate range: {info['first_accepted']} to {info['last_accepted']}; "
        f"{info['null_dates']} empty, {info['unparsed_dates']} unparsed"
    )
    return csv_path


def load(csv_path: Path, out_dir: Path, snapshot: str) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    parquet_path = out_dir / "raw_donations.parquet"
    src = str(csv_path).replace("'", "''")
    dst = str(parquet_path).replace("'", "''")

    con = duckdb.connect()  # in-memory; Parquet is the persistent output
    # Everything stays as text here; typing happens in Phase 2.
    con.execute(
        f"""
        COPY (
            SELECT *, DATE '{snapshot}' AS snapshot_date
            FROM read_csv('{src}', all_varchar = true, header = true)
        ) TO '{dst}' (FORMAT parquet)
        """
    )

    n = con.execute(f"SELECT count(*) FROM read_parquet('{dst}')").fetchone()[0]
    manifest = json.loads((csv_path.parent / "manifest.json").read_text())
    print(f"\nWrote {n} rows to {parquet_path}")
    if n != manifest["rows"]:
        print(
            f"WARNING: Parquet has {n} rows but the CSV parse counted {manifest['rows']}.",
            file=sys.stderr,
        )

    print("\nRows by RegulatedEntityType:")
    for etype, cnt in con.execute(
        f"""
        SELECT coalesce(RegulatedEntityType, '(null)'), count(*) AS n
        FROM read_parquet('{dst}')
        GROUP BY 1 ORDER BY n DESC
        """
    ).fetchall():
        print(f"  {etype:<40} {cnt:>8}")

    print("\nParquet columns:")
    for name, typ, *_ in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{dst}')").fetchall():
        print(f"  {name} ({typ})")
    con.close()


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--raw-dir", default="data/raw/party_funding")
    p.add_argument("--out-dir", default="data/interim/party_funding")
    p.add_argument("--snapshot", help="snapshot label (default: today, YYYY-MM-DD)")
    p.add_argument("--refresh", action="store_true", help="re-download even if today's snapshot exists")
    p.add_argument("--skip-load", action="store_true", help="download only, no Parquet")
    p.add_argument("--base-url", default=BASE_URL)
    args = p.parse_args()

    snapshot = args.snapshot or date.today().isoformat()
    csv_path = pull(args, make_session())
    if not args.skip_load:
        load(csv_path, Path(args.out_dir), snapshot)


if __name__ == "__main__":
    main()
