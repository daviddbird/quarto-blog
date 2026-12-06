#!/usr/bin/env python3
"""
Load the Companies House Free Company Data Product into Parquet.

Input   data/raw/companies_house/<snapshot>/BasicCompanyDataAsOneFile-<snapshot>.csv
        (the "Company data as one file" download, unzipped)
Output  data/interim/companies_house/companies.parquet   (every column as text,
                                                           plus snapshot_date)
        data/interim/companies_house/manifest.json

Column names in the CSV are awkward (leading spaces, dots, mixed case), so they
are normalised to lower_snake_case: ' CompanyNumber' -> 'companynumber',
'RegAddress.PostCode' -> 'regaddress_postcode'. Nothing is cleaned or typed here.

The product only covers companies that are live on the register, so companies
that have since been dissolved are NOT in it. Shared by the party-funding and
waste-operators projects.

Run from the repo root:
  python src/companies_house/load.py
  python src/companies_house/load.py --profile-only     # re-print the profile
  python src/companies_house/load.py --ignore-errors    # if DuckDB rejects rows

Requires: duckdb
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import duckdb

SNAPSHOT_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")
REQUIRED = ("companynumber", "companyname")


def normalise_header(raw: list[str]) -> list[str]:
    """lower_snake_case, unique, never empty."""
    seen: dict[str, int] = {}
    out = []
    for i, h in enumerate(raw):
        s = re.sub(r"[^a-z0-9]+", "_", h.strip().lower()).strip("_") or f"col_{i}"
        n = seen.get(s, 0)
        seen[s] = n + 1
        out.append(s if n == 0 else f"{s}_{n + 1}")
    return out


def _selftest() -> None:
    got = normalise_header(
        ["CompanyName", " CompanyNumber", "RegAddress.PostCode", "SICCode.SicText_1",
         "PreviousName_1.CONDATE", " ", "CompanyName"]
    )
    assert got == [
        "companyname", "companynumber", "regaddress_postcode", "siccode_sictext_1",
        "previousname_1_condate", "col_5", "companyname_2",
    ], got


def esc(path) -> str:
    return str(path).replace("'", "''")


def find_source(raw_dir: Path, explicit: str | None) -> Path:
    if explicit:
        p = Path(explicit)
        if not p.exists():
            sys.exit(f"{p} not found")
        return p
    files = sorted(raw_dir.glob("*/BasicCompanyData*.csv"))
    if not files:
        sys.exit(
            f"No BasicCompanyData*.csv found under {raw_dir}/<snapshot>/.\n"
            "Move the unzipped file there, e.g.\n"
            f"  mkdir -p {raw_dir}/2026-12-06 && mv ~/Downloads/BasicCompanyDataAsOneFile-2026-12-06.csv {raw_dir}/2026-12-06/"
        )
    return files[-1]


def snapshot_of(src: Path) -> str:
    for text in (src.name, src.parent.name):
        m = SNAPSHOT_RE.search(text)
        if m:
            return m.group(1)
    sys.exit(f"Cannot find a YYYY-MM-DD snapshot date in {src}")


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(8 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load(src: Path, out_dir: Path, snapshot: str, ignore_errors: bool) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    dst = out_dir / "companies.parquet"

    with open(src, newline="", encoding="utf-8-sig") as fh:
        header = next(csv.reader(fh))
    names = normalise_header(header)
    missing = [c for c in REQUIRED if c not in names]
    if missing:
        sys.exit(f"Expected columns not found: {missing}. Header was: {names[:10]} ...")
    print(f"{src.name}: {src.stat().st_size / 1e9:.2f} GB, {len(names)} columns")

    cols_sql = ", ".join(f"'{n}': 'VARCHAR'" for n in names)
    extra = ", ignore_errors=true" if ignore_errors else ""
    con = duckdb.connect()
    print("Converting to Parquet (a few minutes)...")
    con.execute(
        f"""
        COPY (
            SELECT *, DATE '{snapshot}' AS snapshot_date
            FROM read_csv('{esc(src)}', header=false, skip=1,
                          columns={{{cols_sql}}}, delim=',', quote='"', escape='"'{extra})
        ) TO '{esc(dst)}' (FORMAT parquet, COMPRESSION zstd)
        """
    )
    rows = con.execute(f"SELECT count(*) FROM read_parquet('{esc(dst)}')").fetchone()[0]
    print(f"Wrote {dst} ({dst.stat().st_size / 1e6:.0f} MB, {rows:,} rows)")
    print("Hashing the source file for the manifest...")
    manifest = {
        "snapshot": snapshot,
        "source_file": src.name,
        "source_bytes": src.stat().st_size,
        "source_sha256": sha256_of(src),
        "rows": rows,
        "columns": names,
        "loaded_at": datetime.now(timezone.utc).isoformat(),
        "ignore_errors": ignore_errors,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2))
    con.close()


def profile(out_dir: Path) -> None:
    dst = out_dir / "companies.parquet"
    if not dst.exists():
        sys.exit(f"{dst} not found: run without --profile-only first")
    con = duckdb.connect()
    con.execute(f"CREATE VIEW c AS SELECT * FROM read_parquet('{esc(dst)}')")
    cols = [r[0] for r in con.execute("DESCRIBE c").fetchall()]
    have = set(cols)

    def show(title, sql, **kw):
        print(f"\n== {title}")
        con.sql(sql).show(max_width=200, **kw)

    print(f"\nColumns ({len(cols)}):")
    print("  " + ", ".join(cols))

    show("Rows and distinct company numbers",
         "SELECT count(*) AS rows, count(DISTINCT companynumber) AS distinct_numbers, "
         "count(*) FILTER (WHERE companynumber IS NULL OR trim(companynumber) = '') AS blank_numbers FROM c")
    show("Company number formats (9 = digit, A = letter)",
         "SELECT regexp_replace(regexp_replace(companynumber, '[0-9]', '9', 'g'), '[A-Za-z]', 'A', 'g') AS pattern, "
         "count(*) AS rows FROM c GROUP BY 1 ORDER BY rows DESC LIMIT 12")
    if "companystatus" in have:
        show("Company status", "SELECT companystatus, count(*) AS rows FROM c GROUP BY 1 ORDER BY rows DESC LIMIT 15")
    else:
        print("\n(column 'companystatus' not found)")
    if "companycategory" in have:
        show("Company category", "SELECT companycategory, count(*) AS rows FROM c GROUP BY 1 ORDER BY rows DESC LIMIT 12")
    if "incorporationdate" in have:
        show("Incorporation date range",
             "SELECT min(try_strptime(incorporationdate, '%d/%m/%Y')) AS first_inc, "
             "max(try_strptime(incorporationdate, '%d/%m/%Y')) AS last_inc, "
             "count(*) FILTER (WHERE try_strptime(incorporationdate, '%d/%m/%Y') IS NULL) AS unparsed_or_blank FROM c")
    if "dissolutiondate" in have:
        show("Rows with a dissolution date (should be few: dissolved companies are not in the product)",
             "SELECT count(nullif(trim(dissolutiondate), '')) AS with_dissolution_date FROM c")

    fill_cols = [x for x in ("siccode_sictext_1", "accounts_accountcategory", "previousname_1_companyname",
                             "regaddress_postcode", "uri") if x in have]
    if fill_cols:
        parts = ", ".join(
            f"round(100.0 * count(nullif(trim({x}), '')) / count(*), 1) AS {x}_pct" for x in fill_cols
        )
        show("Fill rates (% of rows non-blank)", f"SELECT {parts} FROM c")
    show("Five sample rows",
         "SELECT companynumber, companyname, "
         + ", ".join(x for x in ("companystatus", "companycategory", "incorporationdate") if x in have)
         + " FROM c USING SAMPLE 5 ROWS")
    con.close()


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--raw-dir", default="data/raw/companies_house")
    p.add_argument("--out-dir", default="data/interim/companies_house")
    p.add_argument("--src", help="path to the CSV (default: newest under --raw-dir)")
    p.add_argument("--ignore-errors", action="store_true", help="skip rows DuckDB cannot parse")
    p.add_argument("--profile-only", action="store_true", help="skip loading; profile the existing Parquet")
    args = p.parse_args()

    _selftest()
    out_dir = Path(args.out_dir)
    if not args.profile_only:
        src = find_source(Path(args.raw_dir), args.src)
        load(src, out_dir, snapshot_of(src), args.ignore_errors)
    profile(out_dir)


if __name__ == "__main__":
    main()
