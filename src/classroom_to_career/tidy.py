"""Tidy the exams tables (Ofqual, Qualifications Scotland) the school tables
(DfE, Scottish census) and the work tables (DWP Access to Work).

    python -m src.classroom_to_career.tidy

Reads  data/interim/classroom_to_career/ofqual_cells.parquet (from fetch.py)
Writes data/interim/classroom_to_career/ofqual_access.parquet, one row per
release, year, centre type and arrangement:
    n_lo, n_hi        students with the arrangement: lower and upper bound
    pct_lo, pct_hi    the same as a % of students assessed, as published
    assessed          students being assessed
    suppressed        True if any value was a symbol instead of a number:
                      Fewer than 5, [low] rounds to zero, [c] confidential, [x] unavailable

Units are students. A student with several arrangements appears under each type
and once in "Any arrangement" (Ofqual's Total rows).

Scotland, from scotland_cells.parquet:
scotland_authority.parquet  year, authority, requests, entries, pct
    requests: unique subject and level requests with a matching course entry
    entries:  National 5, Higher and Advanced Higher entries (December figures)
    pct:      requests as a % of entries. A share of exam entries, not of students.
scotland_types.parquet      year, arrangement, requests
    one entry can have several types, so types add up to more than the requests

School, from dfe_sen_fsm.parquet and census_cells.parquet:
england_need.parquet        year, level, area, phase, fsm, pupils, sen, spld and percentages
    spld: specific learning difficulty (which includes dyslexia) as the PRIMARY need
    sen:  any special educational need. State-funded schools only.
scotland_dyslexia.parquet   council, dyslexia, pupils, pct: secondary schools, 2025
    dyslexia recorded as a reason for support; a pupil can have several reasons.
    Secondary only, because several councils' all-school figures are suppressed.
england_map.json            council outlines ready for Plotly, checked against DfE's codes
The two nations record need differently, so never compare their levels.

Work, from work_cells.parquet:
work_access.parquet         measure, year, category, people
    measure: approved (table APR03a) or paid (PAY03a), any provision, Great Britain
    category: Total, or primary medical condition. Condition is the FIRST one given on the
    application. There is no category for autism or ADHD, which DWP says may be in Other.
"""
import json
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "interim" / "classroom_to_career"
CELLS = DATA / "ofqual_cells.parquet"
SCOT_CELLS = DATA / "scotland_cells.parquet"
SCOT_AUTHORITY = DATA / "scotland_authority.parquet"
SCOT_TYPES = DATA / "scotland_types.parquet"
ENGLAND_NEED = DATA / "england_need.parquet"
WORK_ACCESS = DATA / "work_access.parquet"
BOUNDARIES = DATA / "boundaries_ctyua_2024.geojson"
ENGLAND_MAP = DATA / "england_map.json"
SCOT_DYSLEXIA = DATA / "scotland_dyslexia.parquet"
CENSUS_YEAR = "2025"  # the 2026 council table is blank in the December partial release
ACCESS = DATA / "ofqual_access.parquet"

SYMBOLS = {"fewer than 5", "[low]", "[c]", "[x]"}
MEASURES = ["n_lo", "n_hi", "pct_lo", "pct_hi", "assessed"]
TABLES = {
    "Table_1": ["year", "arrangement"] + MEASURES,
    "Table_2": ["year", "centre", "arrangement"] + MEASURES,
}


def number(text):
    """'37,400' -> 37400.0, '12.8%' -> 12.8, known symbols -> None. Anything else is an error."""
    if text.strip().lower() in SYMBOLS:
        return None
    return float(text.replace(",", "").rstrip("%"))


def build():
    cells = duckdb.sql(f"SELECT release, sheet, row, col, value FROM '{CELLS}'").fetchall()
    grid = {}
    for release, sheet, row, col, value in cells:
        if sheet in TABLES:
            grid.setdefault((release, sheet, row), {})[col] = value
    records = []
    for (release, sheet, row), d in sorted(grid.items()):
        if " to " not in d.get(1, "") or not d[1][:4].isdigit():
            continue  # titles, notes and headers
        names = TABLES[sheet]
        if len(d) != len(names):
            raise ValueError(f"{release} {sheet} row {row}: expected {len(names)} cells, got {len(d)}")
        rec = {"release": release, "centre": "All centres"}
        rec.update({n: d[i] for i, n in enumerate(names, start=1)})
        values = {m: number(rec[m]) for m in MEASURES}
        rec.update(values)
        rec["suppressed"] = any(v is None for v in values.values())
        rec["year_start"] = int(rec["year"][:4])
        rec["year"] = f"{rec['year'][:4]}/{rec['year'][-2:]}"
        if rec["arrangement"] == "Total":
            rec["arrangement"] = "Any arrangement"
        records.append(rec)
    df = pd.DataFrame(records)[["release", "year", "year_start", "centre", "arrangement"] + MEASURES + ["suppressed"]]
    if df.duplicated(["release", "year", "centre", "arrangement"]).any():
        raise ValueError("duplicate rows in the Ofqual tables")
    if (df["n_lo"] > df["n_hi"]).any():
        raise ValueError("lower bound above upper bound")
    duckdb.sql(f"COPY (SELECT * FROM df) TO '{ACCESS}' (FORMAT parquet)")
    return df


# Qualifications Scotland's council names -> the pupil census's names, so the two can be joined
CENSUS_NAMES = {"City of Glasgow": "Glasgow City", "Comhairle Nan Eilean Siar": "Na h-Eileanan Siar",
                "Perth & Kinross": "Perth and Kinross"}


def scotland_name(text):
    """'The City of Edinburgh Council Education Department' -> 'City of Edinburgh'."""
    for tail in (" Education Department", " Council"):
        text = text.strip()
        if text.endswith(tail):
            text = text[: -len(tail)]
    text = text[4:] if text.startswith("The ") else text
    return CENSUS_NAMES.get(text, text)


def build_scotland():
    sheets = {}
    for release, sheet, row, col, value in duckdb.sql(
            f"SELECT release, sheet, row, col, value FROM '{SCOT_CELLS}'").fetchall():
        sheets.setdefault((release, sheet), {}).setdefault(row, {})[col] = value

    def by_year(sheet, label):
        """{(row label, year): value} for a table with one column per year."""
        rows = sheets["arrangements", sheet]
        start = next(r for r in sorted(rows) if rows[r].get(1) == label)
        years = {c: int(v) for c, v in rows[start].items() if c > 1}
        return {(rows[r][1], y): number(rows[r][c]) for r in sorted(rows) if r > start
                for c, y in years.items() if c in rows[r]}

    entries = {}
    for (release, sheet), rows in sheets.items():
        if not (release.startswith("entries-") and sheet.startswith("EA")):
            continue
        name = scotland_name(rows[1][1].split(" - ", 1)[1])
        header = next(d for d in rows.values() if d.get(1) == "Subject")
        total = next(d for d in rows.values() if d.get(1) == "Total")
        for c, h in header.items():
            if h.startswith("Entries "):
                key = (name, int(h[-4:]))
                entries[key] = entries.get(key, 0) + number(total[c])

    requests = by_year("Table_8", "Education authority")
    published = {y: v for (a, y), v in requests.items() if a == "Total"}
    requests = {(scotland_name(a), y): v for (a, y), v in requests.items() if a != "Total"}
    if set(requests) != set(entries):
        raise ValueError(f"authorities do not match: {set(requests) ^ set(entries)}")
    if len({a for a, _ in requests}) != 32:
        raise ValueError("expected 32 authorities")
    auth = pd.DataFrame([{"year": y, "authority": a, "requests": v, "entries": entries[a, y],
                          "pct": 100 * v / entries[a, y]} for (a, y), v in sorted(requests.items())])
    gap = {y: auth.loc[auth["year"] == y, "requests"].sum() - v for y, v in published.items()}
    if max(abs(v) for v in gap.values()) > 80:  # 32 figures rounded to the nearest 5
        raise ValueError(f"authorities do not add up to the published total: {gap}")

    types = pd.DataFrame([{"year": y, "arrangement": a, "requests": v}
                          for (a, y), v in by_year("Table_6", "Arrangements").items() if a != "Total"])
    duckdb.sql(f"COPY (SELECT * FROM auth) TO '{SCOT_AUTHORITY}' (FORMAT parquet)")
    duckdb.sql(f"COPY (SELECT * FROM types) TO '{SCOT_TYPES}' (FORMAT parquet)")
    return auth, types


def build_england_need():
    df = duckdb.sql(f"""
        SELECT CAST(substr(time_period, 1, 4) AS INTEGER) AS year_start,
               substr(time_period, 1, 4) || '/' || substr(time_period, 5, 2) AS year,
               geographic_level AS level,
               coalesce(nullif(la_name, ''), nullif(region_name, ''), country_name) AS area,
               nullif(new_la_code, '') AS la_code,
               nullif(region_name, '') AS region,
               replace(phase_type_grouping, 'State-funded ', '') AS phase,
               replace(fsm_eligibility, ' for free school meals', '') AS fsm,
               max(CASE WHEN sen_primary_need = 'Total' AND sen_provision = 'Total'
                   THEN CAST(pupil_count AS DOUBLE) END) AS pupils,
               max(CASE WHEN sen_primary_need = 'Total' AND sen_provision = 'No identified SEN'
                   THEN CAST(pupil_count AS DOUBLE) END) AS no_sen,
               max(CASE WHEN sen_primary_need = 'Specific learning difficulty' AND sen_provision = 'Total'
                   THEN CAST(pupil_count AS DOUBLE) END) AS spld
        FROM '{DATA / "dfe_sen_fsm.parquet"}'
        WHERE phase_type_grouping IN ('Total', 'State-funded primary', 'State-funded secondary')
        GROUP BY ALL""").df()
    df = df[df["pupils"] > 0].copy()
    df["sen"] = df["pupils"] - df["no_sen"]
    df["spld_pct"] = 100 * df["spld"] / df["pupils"]
    df["sen_pct"] = 100 * df["sen"] / df["pupils"]
    df = df.drop(columns="no_sen")
    if df.duplicated(["year", "level", "area", "phase", "fsm"]).any():
        raise ValueError("duplicate areas in the DfE data")
    # councils add up to England, every year
    t = df[(df["phase"] == "Total") & (df["fsm"] == "Total")].groupby(["year", "level"])[["pupils", "spld"]].sum().unstack()
    for c in ("pupils", "spld"):
        if (t[c]["Local authority"] != t[c]["National"]).any():
            raise ValueError(f"councils do not add up to England: {c}")
    duckdb.sql(f"COPY (SELECT * FROM df) TO '{ENGLAND_NEED}' (FORMAT parquet)")
    return df


def signed_area(ring):
    return sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(ring, ring[1:])) / 2


def build_england_map(need):
    """Slim the outlines and wind them the way Plotly's maps expect.

    GeoJSON outer rings run anticlockwise, but Plotly (d3) wants them clockwise. Get it
    wrong and one council fills the whole globe.
    """
    data = json.loads(BOUNDARIES.read_text(encoding="utf-8"))
    features = []
    for f in data["features"]:
        geom = f["geometry"]
        polys = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
        wound = []
        for poly in polys:
            rings = []
            for i, ring in enumerate(poly):
                ring = [[round(x, 4), round(y, 4)] for x, y, *_ in ring]
                clockwise = signed_area(ring) < 0
                rings.append(ring if clockwise == (i == 0) else ring[::-1])
            wound.append(rings)
        features.append({"type": "Feature", "id": f["properties"]["CTYUA24CD"], "properties": {},
                         "geometry": {"type": "MultiPolygon", "coordinates": wound}})
    codes = {f["id"] for f in features}
    latest = need[(need["level"] == "Local authority") & (need["year_start"] == need["year_start"].max())]
    missing = set(latest["la_code"]) - codes
    if missing:
        raise ValueError(f"councils with data but no outline: {sorted(missing)}")
    ENGLAND_MAP.write_text(json.dumps({"type": "FeatureCollection", "features": features}, separators=(",", ":")))
    return features


def build_scotland_dyslexia():
    def table(sheet):
        out = {}
        for row, col, value in duckdb.sql(
                f"SELECT row, col, value FROM '{DATA / 'census_cells.parquet'}' "
                f"WHERE release = '{CENSUS_YEAR}' AND sheet = '{sheet}'").fetchall():
            out.setdefault(row, {})[col] = value
        return out

    reasons, asn = table("Table 7.6"), table("Table 7.5")
    head = next(d for d in reasons.values() if d.get(1) == "Local Authority")
    col = next(c for c, v in head.items() if v == "Dyslexia")
    # pupils = pupils with ASN / their published percentage. 7.5a comes first in the sheet.
    pupils = {}
    for r in sorted(asn):
        d = asn[r]
        try:
            pupils.setdefault(d[1], (float(d[2]), float(d[3])))
        except (KeyError, ValueError):
            continue
    rows = []
    for r in sorted(reasons):
        d = reasons[r]
        if d.get(1) not in pupils or col not in d:
            continue
        n, pct = pupils[d[1]]
        rows.append({"council": d[1], "dyslexia": float(d[col]), "pupils": round(n / pct * 100)})
    df = pd.DataFrame(rows)
    df["pct"] = 100 * df["dyslexia"] / df["pupils"]
    councils = df[~df["council"].isin(["Scotland", "Grant aided", "All local authorities"])]
    if len(councils) != 32:
        raise ValueError(f"expected 32 councils, got {len(councils)}")
    total = df.loc[df["council"] == "Scotland", "dyslexia"].iloc[0]
    gap = df.loc[df["council"].isin(list(councils["council"]) + ["Grant aided"]), "dyslexia"].sum() - total
    if gap != 0:
        raise ValueError(f"councils do not add up to Scotland: {gap}")
    duckdb.sql(f"COPY (SELECT * FROM df) TO '{SCOT_DYSLEXIA}' (FORMAT parquet)")
    return df


def build_work():
    rows = []
    for measure, sheet in (("approved", "APR03a"), ("paid", "PAY03a")):
        grid = {}
        for r, c, v in duckdb.sql(f"SELECT row, col, value FROM '{DATA / 'work_cells.parquet'}' "
                                  f"WHERE sheet = '{sheet}'").fetchall():
            grid.setdefault(r, {})[c] = v
        head = next(r for r, d in sorted(grid.items()) if d.get(1) == "Financial Year")
        years = {c: v.split("[")[0].strip() for c, v in grid[head].items() if c > 1}
        section = "Total"
        for r in sorted(grid):
            d = grid[r]
            if r <= head:
                continue
            if len(d) == 1:                       # a section heading, such as "Age"
                section = d[1].split("[")[0].strip()
                continue
            if section not in ("Total", "Primary medical condition"):
                continue
            name = "Total" if section == "Total" else d[1].split("[")[0].strip()
            for c, y in years.items():
                rows.append({"measure": measure, "year": y, "category": name, "people": float(d[c].replace(",", ""))})
    df = pd.DataFrame(rows)
    if df.duplicated(["measure", "year", "category"]).any():
        raise ValueError("duplicate rows in the Access to Work tables")
    # the four headline groups should add up to the total (figures are rounded to the nearest 10)
    w = df.pivot_table(index=["measure", "year"], columns="category", values="people")
    gap = (w[["Not recorded", "Mental health condition", "Musculoskeletal condition", "Other condition"]].sum(axis=1) - w["Total"]).abs()
    if gap.max() > 100:
        raise ValueError(f"conditions do not add up to the total: {gap.idxmax()} {gap.max()}")
    print(f"  Access to Work: conditions add up to the total to within {gap.max():.0f} people")
    duckdb.sql(f"COPY (SELECT * FROM df) TO '{WORK_ACCESS}' (FORMAT parquet)")
    return df


def load():
    return duckdb.sql(f"SELECT * FROM '{ACCESS}'").df()


if __name__ == "__main__":
    out = build()
    print(out.groupby("release").agg(rows=("year", "size"), first=("year", "min"), last=("year", "max"),
                                     suppressed=("suppressed", "sum")))
    print(f"wrote {ACCESS.relative_to(ROOT)} ({len(out):,} rows)")
    auth, types = build_scotland()
    t = auth.groupby("year")[["requests", "entries"]].sum()
    print("\nScotland, all 32 authorities")
    print(t.assign(pct=(100 * t["requests"] / t["entries"]).round(1)))
    print(f"wrote {SCOT_AUTHORITY.relative_to(ROOT)} ({len(auth):,} rows) and {SCOT_TYPES.name} ({len(types):,} rows)")
    need = build_england_need()
    print(f"wrote {ENGLAND_NEED.relative_to(ROOT)} ({len(need):,} rows)")
    dys = build_scotland_dyslexia()
    print(f"wrote {SCOT_DYSLEXIA.relative_to(ROOT)} ({len(dys):,} rows)")
    outlines = build_england_map(need)
    print(f"wrote {ENGLAND_MAP.relative_to(ROOT)} ({len(outlines)} councils, all DfE codes matched)")
    work = build_work()
    print(f"wrote {WORK_ACCESS.relative_to(ROOT)} ({len(work):,} rows)")
