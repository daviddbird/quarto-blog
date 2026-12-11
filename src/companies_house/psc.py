"""Extract corporate owners from the Companies House PSC snapshot.

The "persons with significant control" snapshot is one JSON record per line (about 15 GB
unzipped). Most records are individuals; this keeps only the CURRENT corporate-entity and
legal-person owners, which is what ownership chains between companies are built from.

Reads   data/raw/companies_house/<date>/persons-with-significant-control-snapshot-<date>.txt
        (the newest one, or --src)
Writes  data/interim/companies_house/psc_corporate.parquet
        data/interim/companies_house/psc_manifest.json

Columns written:
  owned_number      company that is owned or controlled
  owner_kind        corporate-entity-... or legal-person-...
  owner_name        the owner's name as notified
  owner_reg_no      the owner's registration number (digits padded to 8; blank if none)
  legal_authority, country_registered   where the owner is registered
  natures           list of "natures of control" (e.g. ownership-of-shares-75-to-100-percent)
  notified_on       date notified
  snapshot_date     date of the snapshot (from the file name)

Run from the repo root (a few minutes; DuckDB streams the file, so memory stays low):
  python src/companies_house/psc.py
  python src/companies_house/psc.py --ignore-errors     # skip malformed lines
  python src/companies_house/psc.py --profile-only      # count record kinds, write nothing

Licence: no explicit licence statement was found for this product. Use it for analysis
with the source and snapshot date given; do not republish the records.

Needs: duckdb
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

import duckdb

RAW = Path("data/raw/companies_house")
OUT_DIR = Path("data/interim/companies_house")
KINDS = ("corporate-entity-person-with-significant-control", "legal-person-person-with-significant-control")

COLUMNS = (
    "{company_number: 'VARCHAR', data: 'STRUCT("
    "kind VARCHAR, name VARCHAR, ceased_on VARCHAR, notified_on VARCHAR, "
    "natures_of_control VARCHAR[], "
    "identification STRUCT(registration_number VARCHAR, legal_authority VARCHAR, country_registered VARCHAR))'}"
)


def esc(path) -> str:
    return str(path).replace("'", "''")


def find_source() -> Path:
    files = sorted(RAW.glob("*/persons-with-significant-control-snapshot-*.txt"))
    if not files:
        sys.exit(f"No PSC snapshot found under {RAW}/<date>/")
    return files[-1]


def snapshot_date(path: Path) -> str:
    m = re.search(r"(\d{4}-\d{2}-\d{2})", path.name)
    return m.group(1) if m else "unknown"


def reader(src: Path, ignore_errors: bool) -> str:
    opts = f"format='newline_delimited', columns={COLUMNS}, maximum_object_size=67108864"
    if ignore_errors:
        opts += ", ignore_errors=true"
    return f"read_json('{esc(src)}', {opts})"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--src", type=Path)
    p.add_argument("--ignore-errors", action="store_true")
    p.add_argument("--profile-only", action="store_true")
    args = p.parse_args()

    src = args.src or find_source()
    snap = snapshot_date(src)
    print(f"Reading {src} ({src.stat().st_size / 1e9:,.1f} GB), snapshot {snap}", flush=True)
    con = duckdb.connect()
    t0 = time.time()

    if args.profile_only:
        con.sql(f"""
            SELECT data.kind AS kind, count(*) AS records,
                   count(*) FILTER (WHERE data.ceased_on IS NOT NULL) AS ceased
            FROM {reader(src, args.ignore_errors)} GROUP BY 1 ORDER BY 2 DESC
        """).show(max_width=200)
        print(f"({time.time() - t0:.0f}s)")
        return

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    dst = OUT_DIR / "psc_corporate.parquet"
    kinds = ", ".join(f"'{k}'" for k in KINDS)
    norm = """CASE WHEN data.identification.registration_number IS NULL THEN NULL
                    WHEN regexp_matches(trim(data.identification.registration_number), '^[0-9]+$')
                         THEN lpad(trim(data.identification.registration_number), 8, '0')
                    ELSE upper(trim(data.identification.registration_number)) END"""
    sql = f"""
        COPY (
            SELECT company_number AS owned_number,
                   data.kind AS owner_kind,
                   data.name AS owner_name,
                   {norm} AS owner_reg_no,
                   data.identification.legal_authority AS legal_authority,
                   data.identification.country_registered AS country_registered,
                   data.natures_of_control AS natures,
                   data.notified_on AS notified_on,
                   DATE '{snap}' AS snapshot_date
            FROM {reader(src, args.ignore_errors)}
            WHERE data.ceased_on IS NULL AND data.kind IN ({kinds})
        ) TO '{esc(dst)}' (FORMAT parquet, COMPRESSION zstd)
    """
    try:
        con.execute(sql)
    except Exception as exc:
        print(f"\nFAILED reading the snapshot:\n{exc}\n\nTry --ignore-errors if a few lines are malformed.", file=sys.stderr)
        raise
    print(f"Wrote {dst} in {time.time() - t0:.0f}s")

    stats = con.sql(f"""
        SELECT count(*) AS rows, count(DISTINCT owned_number) AS owned_companies,
               count(DISTINCT owner_reg_no) AS owners_with_reg_no,
               count(*) FILTER (WHERE owner_reg_no IS NULL) AS rows_without_reg_no
        FROM '{esc(dst)}'
    """).fetchone()
    manifest = {
        "source_file": src.name, "snapshot_date": snap, "rows": stats[0], "owned_companies": stats[1],
        "owners_with_reg_no": stats[2], "rows_without_reg_no": stats[3],
        "filter": "current (not ceased) corporate-entity and legal-person PSCs",
    }
    (OUT_DIR / "psc_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps(manifest, indent=2))

    print("\n== Corporate owners by kind")
    con.sql(f"SELECT owner_kind, count(*) AS rows FROM '{esc(dst)}' GROUP BY 1 ORDER BY 2 DESC").show(max_width=200)
    print("== Most common natures of control")
    con.sql(f"""
        SELECT n AS nature, count(*) AS rows
        FROM (SELECT unnest(natures) AS n FROM '{esc(dst)}') GROUP BY 1 ORDER BY 2 DESC LIMIT 15
    """).show(max_width=200)


if __name__ == "__main__":
    main()
