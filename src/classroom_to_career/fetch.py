"""Fetch official statistics for the classroom-to-career project.

Covers three stages: exams, school and work.

Exams: Ofqual, "Access arrangements for GCSE, AS and A level" (England),
official statistics in development, Open Government Licence v3.0.
  * 2025 to 2026 release (26 Nov 2026): report covers 2021/22 to 2025/26
  * 2024 to 2025 release (27 Nov 2025): report covers 2015/16 to 2024/25
The two releases match records differently, so their figures must not be joined
into one series. Releases before these were withdrawn by Ofqual in July 2025
because they overstated the numbers: do not use them.

Exams: Qualifications Scotland (formerly SQA). Qualifications Scotland confirmed
by email on 21 Dec 2026 that the figures can be used with a link and credit.
  * Assessment Arrangements Statistics 2026 (4 Aug 2026, official statistics in
    development): requests for National 5, Higher and Advanced Higher, 2022 to 2026.
    Requests, not approvals, so not comparable with Ofqual's figures.
  * Attainment Statistics 2026, education authority tables (8 Dec 2026): entries by
    authority, to turn request counts into rates.

School: Department for Education, Special educational needs in England 2025/26,
accredited official statistics, Open Government Licence v3.0. One data set, from the
explore education statistics API (no key): pupils by SEN provision, primary need and
free school meal eligibility, 2015/16 to 2025/26. State-funded schools; independent
schools are excluded. Constituency rows are dropped when tidying.

School: Scottish Government, Pupil census supplementary statistics, Open Government
Licence v3.0. 2025 (full) and 2026 (partial release, December).

Work: Department for Work and Pensions, Access to Work statistics, April 2007 to March
2026 (29 Oct 2026), official statistics in development, Open Government Licence v3.0.
Great Britain. Use this release only: DWP revised approvals for the years ending March
2019 to March 2025 in January 2026, so older copies of the tables are wrong.

Boundaries: Office for National Statistics, Counties and Unitary Authorities (December
2024) Boundaries UK BUC, for the map of England. Source: Office for National Statistics
licensed under the Open Government Licence v.3.0. Contains OS data (c) Crown copyright
and database right 2024. The 2024 set matches DfE's codes: Barnsley and Sheffield were
given new codes in 2025, which DfE's 2025/26 data does not use yet.

The Ofqual and DWP file links are looked up through the GOV.UK Content API, so a replaced file
is picked up without editing this script. Each run saves into a folder named by
download date, with a manifest of URLs and publication dates.

Needs odfpy to read .ods files and openpyxl to read .xlsx files.

Run from the repo root:
    python -m src.classroom_to_career.fetch
    python -m src.classroom_to_career.fetch --only scotland
    python -m src.classroom_to_career.fetch --only dfe       # a large file, over 1.5m rows
    python -m src.classroom_to_career.fetch --only census
    python -m src.classroom_to_career.fetch --only boundaries
    python -m src.classroom_to_career.fetch --only work
    python -m src.classroom_to_career.fetch --refresh   # download again today
    python -m src.classroom_to_career.fetch --rows 12   # show more of each sheet

Outputs
    data/raw/classroom_to_career/<date>/   files as downloaded, manifest.json (Ofqual)
                                           and manifest_<source>.json
    data/interim/classroom_to_career/ofqual_cells.parquet, scotland_cells.parquet,
                                     census_cells.parquet, dfe_sen_fsm.parquet,
                                     work_cells.parquet, boundaries_ctyua_2024.geojson
        every non-empty cell as text: release, sheet, row, col, value
"""
import argparse
import gzip
import json
import shutil
import time
from datetime import date
from pathlib import Path

import duckdb
import pandas as pd
import requests

CONTENT_API = "https://www.gov.uk/api/content"
OFQUAL = {
    "2025-26": "/government/statistics/access-arrangements-for-gcse-as-and-a-level-2025-to-2026-academic-year",
    "2024-25": "/government/statistics/access-arrangements-for-gcse-as-and-a-level-2024-to-2025-academic-year",
}
WORK = {"2025-26": "/government/statistics/access-to-work-statistics-april-2007-to-march-2026"}
SQA = "https://www.sqa.org.uk/sqa/files_ccc/"
SCOTLAND = {
    "arrangements": SQA + "assessment-arrangements-statistics-2026.xlsx",
    "entries-national5": SQA + "attainment-statistics-2026-education-authorities-national5.xlsx",
    "entries-higher": SQA + "attainment-statistics-2026-education-authorities-higher.xlsx",
    "entries-advancedhigher": SQA + "attainment-statistics-2026-education-authorities-advancedhigher.xlsx",
}

DFE_API = "https://api.education.gov.uk/statistics/v1/data-sets"
DFE_SETS = {"sen_fsm": "019df85d-6c83-73fa-9482-734b58f8dc61"}

CENSUS_BASE = ("https://www.gov.scot/binaries/content/documents/govscot/publications/statistics/2019/07/"
               "pupil-census-supplementary-tables/documents/")
CENSUS = {
    y: CENSUS_BASE + f"pupil-census-supplementary-statistics-{y}/pupil-census-supplementary-statistics-{y}/"
                     f"govscot%3Adocument/Pupil%2Bcensus%2Bsupplementary%2Bstatistics%2B{y}%2B{tail}.xlsx"
    for y, tail in (("2025", "-%2BMarch"), ("2026", "December%2Bpartial%2Brelease"))
}

BOUNDARIES = ("https://services1.arcgis.com/ESMARspQHYMw9BZ9/arcgis/rest/services/"
              "Counties_and_Unitary_Authorities_December_2024_Boundaries_UK_BUC/FeatureServer/0/query")

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw" / "classroom_to_career"
OUT = ROOT / "data" / "interim" / "classroom_to_career"

session = requests.Session()
session.headers["User-Agent"] = "davidbird.org classroom-to-career analysis"


def get(url):
    """GET with a few polite retries."""
    for attempt in range(4):
        try:
            r = session.get(url, timeout=120)
            if r.status_code == 404:
                raise SystemExit(f"  not found (404): {url}")
            r.raise_for_status()
            return r
        except requests.RequestException as e:
            if attempt == 3:
                raise
            wait = 5 * (attempt + 1)
            print(f"  retry in {wait}s after: {e}")
            time.sleep(wait)


def download_govuk(folder, pages, prefix, manifest_name, refresh=False):
    """Save the .ods file from each GOV.UK statistics page, and a manifest. Returns the manifest."""
    folder.mkdir(parents=True, exist_ok=True)
    manifest_path = folder / manifest_name
    if manifest_path.exists() and not refresh:
        manifest = json.loads(manifest_path.read_text())
        if all((folder / m["file"]).exists() for m in manifest):
            print(f"already downloaded today: {folder.relative_to(ROOT)} (use --refresh to repeat)")
            return manifest
    manifest = []
    for release, page in pages.items():
        print(f"{prefix} {release}...")
        meta = get(CONTENT_API + page).json()
        if meta.get("withdrawn_notice"):
            print(f"  WARNING: marked as withdrawn: {meta['withdrawn_notice']}")
        files = [a for a in meta["details"]["attachments"] if a["url"].lower().endswith(".ods")]
        if len(files) != 1:
            raise SystemExit(f"  expected 1 .ods file, found {len(files)}: {[a['url'] for a in files]}")
        name = f"{prefix}_{release}.ods"
        (folder / name).write_bytes(get(files[0]["url"]).content)
        manifest.append({"release": release, "file": name, "url": files[0]["url"],
                         "page": "https://www.gov.uk" + page,
                         "published": meta.get("public_updated_at"),
                         "page_updated": meta.get("updated_at"),
                         "retrieved": date.today().isoformat()})
        print(f"  saved {name}, {(folder / name).stat().st_size:,} bytes, published {meta.get('public_updated_at')}")
        time.sleep(1)
    manifest_path.write_text(json.dumps(manifest, indent=2))
    return manifest


def download_ofqual(folder, refresh=False):
    return download_govuk(folder, OFQUAL, "ofqual", "manifest.json", refresh)


def download_work(folder, refresh=False):
    return download_govuk(folder, WORK, "work", "manifest_work.json", refresh)


def download_books(folder, urls, prefix, refresh=False):
    """Save a set of .xlsx workbooks and a manifest. Returns the manifest."""
    folder.mkdir(parents=True, exist_ok=True)
    manifest = []
    for name, url in urls.items():
        path = folder / f"{prefix}_{name}.xlsx"
        if path.exists() and not refresh:
            print(f"already downloaded today: {path.name}")
        else:
            content = get(url).content
            if content[:2] != b"PK":  # an .xlsx file is a zip; anything else is an error page
                raise SystemExit(f"  not an Excel file: {url}")
            path.write_bytes(content)
            print(f"  saved {path.name}, {path.stat().st_size:,} bytes")
            time.sleep(1)
        manifest.append({"release": name, "file": path.name, "url": url,
                         "retrieved": date.today().isoformat()})
    (folder / f"manifest_{prefix}.json").write_text(json.dumps(manifest, indent=2))
    return manifest


def download_scotland(folder, refresh=False):
    return download_books(folder, SCOTLAND, "scotland", refresh)


def download_census(folder, refresh=False):
    return download_books(folder, CENSUS, "census", refresh)


def fetch_boundaries(folder, refresh=False):
    """England's upper-tier councils as GeoJSON, in longitude and latitude."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "boundaries_ctyua_2024.geojson"
    if path.exists() and not refresh:
        print(f"already downloaded today: {path.name}")
    else:
        query = requests.Request("GET", BOUNDARIES, params={
            "where": "CTYUA24CD LIKE 'E%'", "outFields": "CTYUA24CD,CTYUA24NM",
            "outSR": "4326", "geometryPrecision": "4", "f": "geojson"}).prepare().url
        path.write_bytes(get(query).content)
    data = json.loads(path.read_text(encoding="utf-8"))
    if "features" not in data:
        path.unlink()
        raise SystemExit(f"  no boundaries came back: {str(data)[:300]}")
    out = OUT / "boundaries_ctyua_2024.geojson"
    OUT.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, out)
    (folder / "manifest_boundaries.json").write_text(json.dumps(
        [{"file": path.name, "url": BOUNDARIES, "retrieved": date.today().isoformat()}], indent=2))
    print(f"wrote {out.relative_to(ROOT)} ({len(data['features'])} councils, {out.stat().st_size / 1e3:,.0f} KB)")


def fetch_dfe(folder, refresh=False):
    """Stream each DfE data set to disk, then keep national, regional and local authority rows."""
    folder.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = []
    for name, ds in DFE_SETS.items():
        path, url = folder / f"dfe_{name}.csv", f"{DFE_API}/{ds}/csv"
        if path.exists() and not refresh:
            print(f"already downloaded today: {path.name}")
        else:
            print(f"DfE {name}: downloading (this can take a few minutes)...")
            part = path.with_suffix(".part")
            with session.get(url, timeout=300, stream=True) as r:
                r.raise_for_status()
                with open(part, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
            with open(part, "rb") as f:
                if f.read(2) == b"\x1f\x8b":  # still gzipped: unpack it
                    f.seek(0)
                    unpacked = path.with_suffix(".unpacked")
                    with gzip.open(f) as src, open(unpacked, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    unpacked.replace(part)
            part.replace(path)
            print(f"  saved {path.name}, {path.stat().st_size / 1e6:,.0f} MB")
        manifest.append({"release": name, "file": path.name, "url": url, "retrieved": date.today().isoformat()})
        src = f"read_csv('{path}', header=true, all_varchar=true)"
        cols = [c[0] for c in duckdb.sql(f"DESCRIBE SELECT * FROM {src}").fetchall()]
        print(f"  columns: {', '.join(cols)}")
        out = OUT / f"dfe_{name}.parquet"
        duckdb.sql(f"""COPY (SELECT * FROM {src}
                       WHERE geographic_level IN ('National', 'Regional', 'Local authority'))
                       TO '{out}' (FORMAT parquet)""")
        total = duckdb.sql(f"SELECT count(*) FROM {src}").fetchall()[0][0]
        kept = duckdb.sql(f"SELECT count(*) FROM '{out}'").fetchall()[0][0]
        print(f"  {total:,} rows downloaded, {kept:,} kept")
        for c in ("time_period", "geographic_level", "phase_type_grouping", "sen_provision",
                  "sen_primary_need", "fsm_eligibility"):
            if c in cols:
                vals = duckdb.sql(f'SELECT DISTINCT "{c}" FROM \'{out}\' ORDER BY 1').fetchall()
                print(f"  {c}: {' | '.join(str(v[0]) for v in vals)}")
        print(f"wrote {out.relative_to(ROOT)}")
    (folder / "manifest_dfe.json").write_text(json.dumps(manifest, indent=2))


def read_cells(path, release):
    """Every non-empty cell of every sheet, as text, in long form."""
    frames = []
    # keep_default_na=False: symbols such as "NA" or "z" in these tables carry meaning
    sheets = pd.read_excel(path, engine="odf" if path.suffix == ".ods" else "openpyxl", sheet_name=None, header=None, dtype=object,
                           keep_default_na=False)
    for sheet, df in sheets.items():
        for r, row in enumerate(df.itertuples(index=False), start=1):
            for c, v in enumerate(row, start=1):
                if v is None or v != v or str(v).strip() == "":
                    continue
                frames.append((release, sheet, r, c, str(v).strip()))
    return pd.DataFrame(frames, columns=["release", "sheet", "row", "col", "value"])


def preview(cells, rows, max_sheets=12):
    """Show what came back: each sheet's size and its first non-empty rows."""
    for release, book in cells.groupby("release", sort=False):
        names = list(book["sheet"].unique())
        print(f"\n##### {release}: {len(names)} sheets: {', '.join(names)}")
        for sheet in names[:max_sheets]:
            g = book[book["sheet"] == sheet]
            print(f"\n=== {release} | {sheet} | {g['row'].max()} rows x {g['col'].max()} cols")
            for r in sorted(g["row"].unique())[:rows]:
                line = " | ".join(v[:60] for v in g[g["row"] == r].sort_values("col")["value"])
                print(f"  {r:>3}: {line[:300]}")


def save(cells, name):
    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / f"{name}.parquet"
    duckdb.sql(f"COPY (SELECT * FROM cells) TO '{out}' (FORMAT parquet)")
    n = duckdb.sql(f"SELECT count(*) FROM '{out}'").fetchall()[0][0]
    print(f"\nwrote {out.relative_to(ROOT)} ({n:,} cells)")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--only", choices=["ofqual", "scotland", "dfe", "census", "boundaries", "work"], help="fetch one source only")
    p.add_argument("--refresh", action="store_true", help="download again even if today's files exist")
    p.add_argument("--rows", type=int, default=7, help="rows of each sheet to print")
    args = p.parse_args()

    folder = RAW / date.today().isoformat()
    sources = {"ofqual": download_ofqual, "scotland": download_scotland, "census": download_census,
               "work": download_work}
    for source, fetch_files in sources.items():
        if args.only and args.only != source:
            continue
        manifest = fetch_files(folder, args.refresh)
        cells = pd.concat([read_cells(folder / m["file"], m["release"]) for m in manifest], ignore_index=True)
        preview(cells, args.rows, max_sheets=0 if source == "census" else 12)
        save(cells, f"{source}_cells")
    if args.only in (None, "boundaries"):
        fetch_boundaries(folder, args.refresh)
    if args.only in (None, "dfe"):
        fetch_dfe(folder, args.refresh)


if __name__ == "__main__":
    main()
