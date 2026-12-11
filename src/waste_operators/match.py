"""Match Environment Agency waste operators to Companies House companies.

Stages, in order. Each operator ends in exactly one `stage`:

  exact_unique / exact_previous_name / exact_tiebreak
        same standardised name AND same legal form (Ltd = Limited). Unique company,
        unique via a PREVIOUS name of a live company, or several companies resolved by
        tie-breakers (current name, then Active status, then a waste-sector SIC code).
  stem_unique / stem_previous_name / stem_tiebreak
        the operator name has no legal form (sole traders, partnerships), so only the
        stem is compared. Lower confidence.
  squashed_unique / squashed_previous_name / squashed_tiebreak
        same legal form and the same name once spaces are ignored and "co" is read as
        "company" (N R S = NRS, M A C = MAC, O' BRIEN = O'BRIEN). Deterministic, so it
        runs before any fuzzy matching. Only for names that have a legal form.
  exact_ambiguous / stem_ambiguous
        several companies are equally good: NOT matched.
  review_form_differs
        a company has the same stem but a different legal form (for example Ltd vs PLC,
        which are different legal entities). NOT matched; listed for review.
  fuzzy_unique / fuzzy_previous_name / fuzzy_tiebreak / fuzzy_ambiguous
        no exact candidate; similar names (rapidfuzz ratio >= cutoff) over ALL live
        companies, with the same tie-breakers. Only for names with a legal form, and the
        first two letters (ignoring spaces) must agree. Medium confidence.
  unmatched
        no candidate at all (often a dissolved, renamed or non-company operator).
  public_body / individual_not_matched
        not attempted: councils are not companies, and matching individuals' names
        to companies is unsafe.

The same standardiser (clean.split_legal_form) is applied to both sides. Companies
House names are standardised once and cached (about 3 to 6 minutes the first time).

Run from the repo root:
  python src/waste_operators/match.py
  python src/waste_operators/match.py --no-fuzzy
  python src/waste_operators/match.py --force-names     # rebuild the name cache

Inputs : data/interim/operators_in_scope.parquet   (from notebooks/waste-explore.ipynb)
         data/interim/companies_house/companies.parquet
Outputs: data/interim/waste_operators/operator_matches.parquet
         data/interim/companies_house/company_names_std.parquet  (cache)

Needs: duckdb, pandas, numpy; rapidfuzz for the fuzzy stage.
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from waste_operators.clean import classify_operator, split_legal_form  # noqa: E402

OPS = Path("data/interim/operators_in_scope.parquet")
CH = Path("data/interim/companies_house/companies.parquet")
NAMES = Path("data/interim/companies_house/company_names_std.parquet")
OUT = Path("data/interim/waste_operators")

PREV_COLS = [f"previousname_{i}_companyname" for i in range(1, 11)]
SIC_COLS = [f"siccode_sictext_{i}" for i in range(1, 5)]
WASTE_SIC = re.compile(r"^\s*(37|38|39|46770)")  # sewerage, waste, remediation, wholesale of waste
FORM_CANON = {"ltd": "limited"}
SKIP_KINDS = {"public_body": "public_body", "individual_or_unregistered": "individual_not_matched"}
NON_GB = re.compile(r"^(NI|NF|NC|R0|FC|BR|OE|SF|NR|ZC)")  # Northern Ireland, overseas, etc.
SCORE_GAP = 3.0  # fuzzy: best must beat the runner-up by this much to win without other evidence


def esc(path) -> str:
    return str(path).replace("'", "''")


def canon_form(form: str) -> str:
    return FORM_CANON.get(form, form)


def squash(stem: str) -> str:
    """Key that ignores spaces and reads 'co' as 'company': 'm a c skip hire' == 'mac skip hire'."""
    return re.sub(r"\bco\b", "company", stem).replace(" ", "")


def standardise(name) -> tuple[str, str]:
    stem, form = split_legal_form(name)
    return stem, canon_form(form)


# --------------------------------------------------------------------------
# choosing one company from several candidates (pure Python, unit-tested)
# --------------------------------------------------------------------------
def choose(c: pd.DataFrame):
    """Pick the company for ONE operator from its candidate rows.

    c needs: company_number, name_type ('current'/'previous'), status, waste_sic (bool),
    score (100 for exact name matches). Returns (outcome, chosen_row_or_None, n_companies,
    rules, candidates) with outcome in unique / previous_name / tiebreak / ambiguous, and
    rules naming the tie-breakers that narrowed the choice (for example "active>waste_sic").
    """
    c = c.assign(_cur=(c["name_type"] == "current"))
    c = c.sort_values(["_cur", "score"], ascending=[False, False]).drop_duplicates("company_number")
    n = len(c)
    if n == 0:
        return None, None, 0, "", c
    if n == 1:
        row = c.iloc[0]
        return ("unique" if row["name_type"] == "current" else "previous_name"), row, 1, "", c

    s = c
    rules = []
    steps = [
        ("current_name", lambda d: d[d["_cur"]]),
        ("active", lambda d: d[d["status"] == "Active"]),
        ("gb_registered", lambda d: d[~d["company_number"].str.match(NON_GB)]),
        ("waste_sic", lambda d: d[d["waste_sic"]]),
    ]
    for name, keep in steps:
        k = keep(s)
        if 0 < len(k) < len(s):
            s = k
            rules.append(name)
    if len(s) > 1:
        ranked = s.sort_values("score", ascending=False)
        if ranked.iloc[0]["score"] - ranked.iloc[1]["score"] >= SCORE_GAP:
            s = ranked.iloc[:1]
            rules.append("score_gap")
    if len(s) == 1:
        return "tiebreak", s.iloc[0], n, ">".join(rules), c
    return "ambiguous", None, n, ">".join(rules), c


def decide(cands: pd.DataFrame, prefix_for) -> pd.DataFrame:
    """One decision row per operator. prefix_for(group) gives the stage prefix."""
    rows = []
    for op, g in cands.groupby("operator", sort=False):
        outcome, row, n, rules, c = choose(g)
        rec = {"operator": op, "stage": f"{prefix_for(g)}_{outcome}", "n_candidates": n,
               "company_number": None, "score": None, "note": None, "matched_name": None,
               "name_type": None, "rule": rules or None}
        if row is not None:
            rec.update(company_number=row["company_number"], score=float(row["score"]),
                       matched_name=row["name"], name_type=row["name_type"])
            if outcome == "tiebreak":
                others = c[c["company_number"] != row["company_number"]].head(3)
                rec["note"] = "also: " + "; ".join(
                    f"{r.company_number} {r.name} [{r.status}]" for r in others.itertuples())
        else:
            rec["note"] = "; ".join(f"{r.company_number} {r.name}" for r in c.head(3).itertuples())
        rows.append(rec)
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------
# step 0: standardised Companies House names (cached)
# --------------------------------------------------------------------------
def build_names(con, force: bool) -> None:
    if NAMES.exists() and not force:
        cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM '{esc(NAMES)}'").fetchall()]
        if "squashed" in cols:
            print(f"Using cached {NAMES}")
            return
        print("The cached names lack the 'squashed' column; rebuilding")
    t0 = time.time()
    union = " UNION ".join(
        ["SELECT companyname AS name FROM ch"] + [f"SELECT {c} FROM ch" for c in PREV_COLS]
    )
    names = con.sql(
        f"SELECT name FROM ({union}) WHERE name IS NOT NULL AND trim(name) <> ''"
    ).df()
    print(f"Standardising {len(names):,} distinct Companies House names (a few minutes) ...", flush=True)
    pairs = [standardise(n) for n in names["name"]]
    names["stem"] = [p[0] for p in pairs]
    names["legal_form"] = [p[1] for p in pairs]
    names["squashed"] = [squash(x) for x in names["stem"]]
    con.register("name_std", names)
    parts = ["""SELECT c.companynumber AS company_number, 'current' AS name_type, c.companyname AS name,
                      s.stem, s.legal_form, s.squashed
               FROM ch c JOIN name_std s ON s.name = c.companyname WHERE s.stem <> ''"""]
    for col in PREV_COLS:
        parts.append(
            f"""SELECT c.companynumber, 'previous', c.{col}, s.stem, s.legal_form, s.squashed
                FROM ch c JOIN name_std s ON s.name = c.{col} WHERE s.stem <> ''"""
        )
    NAMES.parent.mkdir(parents=True, exist_ok=True)
    con.execute(f"COPY ({' UNION ALL '.join(parts)}) TO '{esc(NAMES)}' (FORMAT parquet, COMPRESSION zstd)")
    con.unregister("name_std")
    n = con.sql(f"SELECT count(*), count(DISTINCT stem) FROM '{esc(NAMES)}'").fetchone()
    print(f"Wrote {NAMES}: {n[0]:,} name rows, {n[1]:,} distinct stems ({time.time() - t0:.0f}s)")


def company_info(con, numbers) -> pd.DataFrame:
    nums = pd.DataFrame({"company_number": sorted(set(numbers))})
    con.register("nums", nums)
    sic = ", ".join(f"c.{c}" for c in SIC_COLS)
    df = con.sql(f"""
        SELECT c.companynumber AS company_number, c.companyname AS ch_name,
               c.companystatus AS status, c.companycategory AS ch_category,
               CAST(try_strptime(c.incorporationdate, '%d/%m/%Y') AS DATE) AS incorporation_date,
               c.regaddress_postcode AS postcode, {sic}
        FROM ch c JOIN nums n ON n.company_number = c.companynumber
    """).df()
    con.unregister("nums")
    df["waste_sic"] = df[SIC_COLS].apply(
        lambda r: any(isinstance(v, str) and WASTE_SIC.match(v) for v in r), axis=1
    )
    df["sic1"] = df["siccode_sictext_1"]
    return df.drop(columns=SIC_COLS)


def with_info(con, cands: pd.DataFrame) -> pd.DataFrame:
    info = company_info(con, cands["company_number"])
    return cands.merge(info.drop(columns=["ch_name"]), on="company_number", how="left")


# --------------------------------------------------------------------------
# stages
# --------------------------------------------------------------------------
def key_candidates(con, el: pd.DataFrame, key: str) -> pd.DataFrame:
    """Companies whose standardised name has the same `key` ('stem' or 'squashed') as an operator."""
    keys = pd.DataFrame({"k": el[key].unique()})
    con.register("keys", keys)
    hits = con.sql(f"""
        SELECT k.k AS {key}, n.company_number, n.name, n.name_type, n.legal_form AS ch_form
        FROM keys k JOIN '{esc(NAMES)}' n ON n.{key} = k.k
    """).df()
    con.unregister("keys")
    cands = el[["operator", key, "legal_form"]].merge(hits, on=key, how="inner")
    cands["score"] = 100.0
    return cands


def fuzzy_candidates(con, queries: pd.DataFrame, cutoff: float, min_len: int, chunk: int = 40) -> pd.DataFrame:
    try:
        import numpy as np
        from rapidfuzz import fuzz, process
    except ImportError:
        sys.exit("The fuzzy stage needs rapidfuzz: pip install rapidfuzz (or run with --no-fuzzy)")
    stems = con.sql(f"SELECT DISTINCT stem FROM '{esc(NAMES)}'").df()["stem"].tolist()
    qstems = [s for s in queries["stem"].unique() if len(s) >= min_len]
    print(f"Fuzzy: {len(qstems):,} operator stems against {len(stems):,} company stems (cutoff {cutoff:g}) ...", flush=True)
    hits = []
    t0 = time.time()
    for start in range(0, len(qstems), chunk):
        q = qstems[start:start + chunk]
        m = process.cdist(q, stems, scorer=fuzz.ratio, dtype=np.uint8, score_cutoff=cutoff, workers=-1)
        for i, row in enumerate(m):
            for j in np.nonzero(row)[0]:
                if stems[j] != q[i] and squash(stems[j])[:2] == squash(q[i])[:2]:
                    hits.append((q[i], stems[j], float(row[j])))
        done = min(start + chunk, len(qstems))
        print(f"  {done:,}/{len(qstems):,} ({time.time() - t0:.0f}s)", flush=True)
    if not hits:
        return pd.DataFrame()
    h = pd.DataFrame(hits, columns=["op_stem", "stem", "score"])
    con.register("hit_stems", pd.DataFrame({"stem": h["stem"].unique()}))
    rows = con.sql(f"""
        SELECT n.stem, n.company_number, n.name, n.name_type, n.legal_form AS ch_form
        FROM '{esc(NAMES)}' n JOIN hit_stems s ON s.stem = n.stem
    """).df()
    con.unregister("hit_stems")
    h = h.merge(rows, on="stem", how="inner")
    cands = queries[["operator", "stem", "legal_form"]].rename(columns={"stem": "op_stem"}).merge(h, on="op_stem")
    return cands.drop(columns=["op_stem"])


def prefix_exact(g: pd.DataFrame) -> str:
    return "exact" if g["legal_form"].iloc[0] else "stem"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--no-fuzzy", action="store_true")
    p.add_argument("--force-names", action="store_true")
    p.add_argument("--fuzzy-cutoff", type=float, default=90.0)
    p.add_argument("--min-len", type=int, default=8, help="shortest stem allowed in the fuzzy stage")
    args = p.parse_args()

    for f in (OPS, CH):
        if not f.exists():
            sys.exit(f"{f} not found")
    import duckdb

    con = duckdb.connect()
    con.execute(f"CREATE VIEW ch AS SELECT * FROM read_parquet('{esc(CH)}')")
    build_names(con, args.force_names)

    ops = con.sql(f"SELECT operator, permits, tonnes_received FROM '{esc(OPS)}'").df()
    pairs = ops["operator"].map(standardise)
    ops["stem"] = [x[0] for x in pairs]
    ops["legal_form"] = [x[1] for x in pairs]
    ops["squashed"] = ops["stem"].map(squash)
    ops["kind"] = ops["operator"].map(classify_operator)
    ops["tonnes_received"] = ops["tonnes_received"].astype(float)
    total_t = ops["tonnes_received"].sum()
    print(f"{len(ops):,} operators in scope, {total_t / 1e6:,.1f}M tonnes received")

    skip = ops["kind"].isin(SKIP_KINDS) | (ops["stem"] == "")
    el = ops[~skip]
    decisions = []

    # exact (stem + form) and stem-only for names with no legal form
    cands = key_candidates(con, el, "stem")
    compat = cands[(cands["legal_form"] == "") | (cands["ch_form"] == cands["legal_form"])]
    differs = cands[~cands["operator"].isin(compat["operator"])]
    if len(compat):
        compat = with_info(con, compat)
        decisions.append(decide(compat, prefix_exact))
    review = pd.DataFrame({"operator": sorted(set(differs["operator"]))})
    if len(review):
        d = differs.drop_duplicates(["operator", "company_number"])
        note = {
            op: "; ".join(f"{r.company_number} {r.name}" for r in g.head(3).itertuples())
            for op, g in d.groupby("operator")
        }
        review["stage"] = "review_form_differs"
        review["n_candidates"] = review["operator"].map(d.groupby("operator").size())
        review["note"] = review["operator"].map(note)
        decisions.append(review)

    decided = set().union(*[set(d["operator"]) for d in decisions]) if decisions else set()

    # same name once spaces are ignored (names with a legal form only)
    left = el[~el["operator"].isin(decided) & (el["legal_form"] != "")]
    if len(left):
        sq = key_candidates(con, left, "squashed")
        sq = sq[sq["ch_form"] == sq["legal_form"]]
        if len(sq):
            decisions.append(decide(with_info(con, sq), lambda g: "squashed"))
            decided |= set(decisions[-1]["operator"])

    # fuzzy for what is left (names with a legal form only)
    left = el[~el["operator"].isin(decided) & (el["legal_form"] != "")]
    if not args.no_fuzzy and len(left):
        fc = fuzzy_candidates(con, left, args.fuzzy_cutoff, args.min_len)
        if len(fc):
            fc = fc[(fc["legal_form"] == "") | (fc["ch_form"] == "") | (fc["ch_form"] == fc["legal_form"])]
        if len(fc):
            fc = with_info(con, fc)
            decisions.append(decide(fc, lambda g: "fuzzy"))
            decided |= set(decisions[-1]["operator"])

    res = pd.concat(decisions, ignore_index=True) if decisions else pd.DataFrame(columns=["operator", "stage"])
    out = ops.drop(columns=["squashed"]).merge(res, on="operator", how="left")
    out.loc[out["stage"].isna() & out["kind"].isin(SKIP_KINDS), "stage"] = out["kind"].map(SKIP_KINDS)
    out.loc[out["stage"].isna() & (out["stem"] == ""), "stage"] = "individual_not_matched"
    out["stage"] = out["stage"].fillna("unmatched")

    matched_numbers = out["company_number"].dropna().unique()
    if len(matched_numbers):
        info = company_info(con, matched_numbers).drop(columns=["waste_sic"]).rename(columns={"status": "ch_status"})
        out = out.merge(info, on="company_number", how="left")
    OUT.mkdir(parents=True, exist_ok=True)
    dst = OUT / "operator_matches.parquet"
    write_parquet(con, out, dst)
    print(f"\nWrote {dst}")
    assert len(out) == len(ops), "row count changed"

    summarise(con, out, total_t)


def write_parquet(con, df: pd.DataFrame, dst: Path) -> None:
    """Write through DuckDB so pyarrow is not needed."""
    con.register("final_df", df)
    con.execute(f"COPY final_df TO '{esc(dst)}' (FORMAT parquet)")
    con.unregister("final_df")


def summarise(con, out: pd.DataFrame, total_t: float) -> None:
    con.register("m", out)

    def show(title, sql):
        print(f"\n== {title}")
        con.sql(sql).show(max_width=230, max_rows=40)

    show("Outcome by stage (operators, tonnes, share of in-scope tonnes)", f"""
        SELECT stage, count(*) AS operators, round(sum(tonnes_received) / 1e6, 2) AS tonnes_m,
               round(100 * sum(tonnes_received) / {total_t}, 1) AS pct_tonnes
        FROM m GROUP BY 1 ORDER BY tonnes_m DESC
    """)
    show("Matched to a company (any stage with a company number)", f"""
        SELECT count(*) AS operators, count(DISTINCT company_number) AS distinct_companies,
               round(100 * sum(tonnes_received) / {total_t}, 1) AS pct_tonnes
        FROM m WHERE company_number IS NOT NULL
    """)
    show("Largest operators with their match (top 25 by tonnes)", """
        SELECT operator, round(tonnes_received / 1e6, 2) AS tonnes_m, stage, company_number, matched_name
        FROM m ORDER BY tonnes_received DESC LIMIT 25
    """)
    show("Largest operators NOT matched to a company (top 25 by tonnes)", """
        SELECT operator, kind, round(tonnes_received / 1e3) AS tonnes_k, stage, note
        FROM m WHERE company_number IS NULL AND kind IN ('company', 'unclear')
        ORDER BY tonnes_received DESC LIMIT 25
    """)
    show("Tie-break decisions: check the biggest by hand (top 25 by tonnes)", """
        SELECT operator, round(tonnes_received / 1e6, 2) AS tonnes_m, stage, company_number, rule, note
        FROM m WHERE stage LIKE '%tiebreak' ORDER BY tonnes_received DESC LIMIT 25
    """)
    show("Fuzzy matches to review (top 25 by tonnes)", """
        SELECT operator, matched_name, round(score) AS score, stage, round(tonnes_received / 1e3) AS tonnes_k
        FROM m WHERE stage LIKE 'fuzzy%' AND company_number IS NOT NULL
        ORDER BY tonnes_received DESC LIMIT 25
    """)
    show("Several operator names that resolve to the SAME company (top 15 by tonnes)", """
        SELECT company_number, any_value(ch_name) AS ch_name, count(*) AS operator_names,
               round(sum(tonnes_received) / 1e6, 2) AS tonnes_m
        FROM m WHERE company_number IS NOT NULL GROUP BY 1 HAVING count(*) > 1
        ORDER BY sum(tonnes_received) DESC LIMIT 15
    """)
    con.unregister("m")


if __name__ == "__main__":
    main()
