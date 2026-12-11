"""Roll matched waste operators up to their ultimate parent group.

For every operator matched to a Companies House company (match.py), follow the chain of
MAJORITY corporate owners recorded in the PSC register until it stops, and record why:

  top                    the chain ended at a company with no corporate owner we can follow
  reason = no_corporate_owner   no corporate PSC on record (owned by individuals, or exempt)
  reason = corporate_minority_only   corporate owners exist but none has majority control
  reason = ambiguous_owners     several owners tie for the strongest control: not guessed
  reason = foreign_owner        the top owner is registered abroad (a foreign parent)
  reason = uk_owner_not_live    the top owner is a UK company that is not in the live file (dissolved)
  reason = public_body_owner    the top owner is a council or government body (no company number)
  reason = cycle                the chain loops (owners own each other): stopped
  reason = max_depth            the chain is longer than 15 levels: stopped

Majority control = ownership of shares or voting rights of 50 to 100 percent, a right to
share surplus assets of 50 to 100 percent (LLPs), or the right to appoint and remove the
board. A company with one such corporate owner is followed to that owner; the owner is
treated as UK only if its registration number is a live Companies House company AND the
name or legal authority agrees (a foreign registry number can collide with a UK one).

Operators without a company (councils, individuals, unmatched) stay on their own.

Reads   data/interim/waste_operators/operator_matches.parquet   (match.py)
        data/interim/companies_house/psc_corporate.parquet      (psc.py)
        data/interim/companies_house/companies.parquet
Writes  data/interim/waste_operators/operator_groups.parquet

Run from the repo root:
  python src/waste_operators/rollup.py
"""

from __future__ import annotations

import re
import sys
from collections import defaultdict
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from waste_operators.clean import classify_operator, split_legal_form  # noqa: E402

MATCHES = Path("data/interim/waste_operators/operator_matches.parquet")
PSC = Path("data/interim/companies_house/psc_corporate.parquet")
CH = Path("data/interim/companies_house/companies.parquet")
OUT = Path("data/interim/waste_operators/operator_groups.parquet")
NAMES = Path("data/interim/companies_house/company_names_std.parquet")
MAX_DEPTH = 15

_SHARE = re.compile(r"^(ownership-of-shares|voting-rights|right-to-share-surplus-assets)-(25-to-50|50-to-75|75-to-100)-percent")
_APPOINT = re.compile(r"^right-to-appoint-and-remove-(directors|members)")
# Explicitly UK law only. A bare "Companies Act" (or Ireland's Companies Act 2014) is NOT enough.
_GOV = re.compile(r"secretary of state|department for|ministry of|crown estate|his majesty|\\bhm\\b", re.I)
_UK_AUTH = re.compile(
    r"companies act 2006|companies act 1985|companies act 1989|companies acts|"
    r"limited liability partnerships? act 2000|northern ireland|england|scotland|wales|"
    r"united kingdom|great britain|\buk\b", re.I)


def _val(v):
    """Missing values from DuckDB/pandas (None, NaN, pd.NA) become None."""
    if v is None or v is pd.NA or (isinstance(v, float) and v != v):
        return None
    return v


def _list(v) -> list:
    if v is None or v is pd.NA:
        return []
    try:
        return list(v)
    except TypeError:
        return []


def strength(natures) -> int:
    """0 = no majority control; 2 = 50 to 75 percent or board control; 3 = 75 to 100 percent."""
    best = 0
    for n in natures or []:
        m = _SHARE.match(n)
        if m:
            band = m.group(2)
            best = max(best, 3 if band == "75-to-100" else 2 if band == "50-to-75" else 0)
        elif _APPOINT.match(n):
            best = max(best, 2)
    return best


def stem(name) -> str:
    return split_legal_form(name)[0].replace(" ", "")


def owner_is_uk(e: dict) -> bool:
    """A live UK company whose name (or stated legal authority) agrees with the PSC record."""
    if not e.get("owner_ch_name"):
        return False
    if e.get("resolved"):  # matched to a unique live company on exact name + legal form
        return True
    if _UK_AUTH.search(e.get("legal_authority") or ""):
        return True
    return stem(e.get("owner_name")) == stem(e["owner_ch_name"])


def walk(start: str, edges: dict, ch_name: dict) -> dict:
    """Follow majority owners upward from `start`. Returns the top, the path and why it stopped."""
    path = [start]
    seen = {start}
    cur = start
    reason = "no_corporate_owner"
    top_key, top_name = start, ch_name.get(start, start)
    stop_owner = stop_reg = None
    for _ in range(MAX_DEPTH):
        owners = edges.get(cur, [])
        if not owners:
            reason = "no_corporate_owner"
            break
        scored = [(strength(e["natures"]), e) for e in owners]
        top_s = max(s for s, _ in scored)
        if top_s == 0:
            reason = "corporate_minority_only"
            break
        best = [e for s, e in scored if s == top_s]
        ids = {(e.get("owner_reg_no") or "") + "|" + stem(e.get("owner_name")) for e in best}
        if len(ids) > 1:
            reason = "ambiguous_owners"
            break
        e = best[0]
        if owner_is_uk(e):
            nxt = e["owner_reg_no"]
            if nxt in seen:
                reason = "cycle"
                break
            path.append(nxt)
            seen.add(nxt)
            cur = nxt
            top_key, top_name = nxt, e["owner_ch_name"]
            reason = "no_corporate_owner"  # may be overwritten by the next iteration
        else:
            oname = e.get("owner_name") or ""
            pub = classify_operator(oname) == "public_body" or bool(_GOV.search(oname))
            top_key = ("public:" if pub else "foreign:") + stem(oname)
            top_name = oname or "unknown"
            stop_owner, stop_reg = e.get("owner_name"), e.get("owner_reg_no")
            if pub:
                reason = "public_body_owner"
            elif _UK_AUTH.search(e.get("legal_authority") or ""):
                reason = "uk_owner_not_live"
            else:
                reason = "foreign_owner"
            break
    else:
        reason = "max_depth"
    return {"top_key": top_key, "top_name": top_name, "levels": len(path) - 1,
            "stop_reason": reason, "stop_owner": stop_owner, "stop_owner_reg": stop_reg,
            "path": " > ".join(ch_name.get(p, p) for p in path)}


def squash(stem_: str) -> str:
    return re.sub(r"\bco\b", "company", stem_).replace(" ", "")


def resolve_owners(con, e: pd.DataFrame) -> pd.DataFrame:
    """Owners recorded with NO registration number: match on exact name + legal form to ONE live company.

    Only when the stated legal authority is blank or explicitly UK, and only when the match is unique.
    """
    e = e.copy()
    e["resolved"] = False
    if not NAMES.exists():
        print(f"  ({NAMES} not found: owners without a registration number are not resolved)")
        return e
    no_reg = e["owner_reg_no"].isna() | (e["owner_reg_no"].astype(str).str.strip() == "")
    auth_ok = e["legal_authority"].isna() | e["legal_authority"].fillna("").str.strip().eq("") | \
        e["legal_authority"].fillna("").map(lambda a: bool(_UK_AUTH.search(a)))
    todo = no_reg & auth_ok & e["owner_name"].notna()
    rows = []
    for n in sorted(set(e.loc[todo, "owner_name"])):
        st, form = split_legal_form(n)
        if form and len(st) >= 4:
            rows.append((n, squash(st), form))
    if not rows:
        return e
    con.register("owner_keys", pd.DataFrame(rows, columns=["owner_name", "squashed", "legal_form"]))
    hit = con.sql(f"""
        SELECT k.owner_name, any_value(s.company_number) AS rn, any_value(c.companyname) AS cname
        FROM owner_keys k
        JOIN '{NAMES.as_posix()}' s ON s.squashed = k.squashed AND s.legal_form = k.legal_form
        JOIN '{CH.as_posix()}' c ON c.companynumber = s.company_number
        WHERE s.name_type NOT LIKE '%prev%'
        GROUP BY k.owner_name HAVING count(DISTINCT s.company_number) = 1
    """).df()
    rn = dict(zip(hit["owner_name"], hit["rn"]))
    cn = dict(zip(hit["owner_name"], hit["cname"]))
    m = todo & e["owner_name"].isin(rn)
    e.loc[m, "owner_reg_no"] = e.loc[m, "owner_name"].map(rn)
    e.loc[m, "owner_ch_name"] = e.loc[m, "owner_name"].map(cn)
    e.loc[m, "resolved"] = True
    print(f"  {int(no_reg.sum()):,} owner records have no registration number; "
          f"{int(m.sum()):,} resolved by exact name to a unique live company")
    return e


def top_shares(values: pd.Series, total: float):
    v = values.sort_values(ascending=False)
    return len(v), v.iloc[0] / total, v.iloc[:5].sum() / total, v.iloc[:10].sum() / total


def main() -> None:
    for f in (MATCHES, PSC, CH):
        if not f.exists():
            sys.exit(f"{f} not found")
    import duckdb

    con = duckdb.connect()
    m = con.sql(f"SELECT * FROM '{MATCHES.as_posix()}'").df()
    m["tonnes_received"] = m["tonnes_received"].astype(float)
    total = m["tonnes_received"].sum()
    print(f"{len(m):,} operators, {total / 1e6:,.1f}M tonnes; {m['company_number'].notna().sum():,} matched to a company")

    print("Loading PSC corporate owners ...", flush=True)
    e = con.sql(f"""
        SELECT p.owned_number, p.owner_reg_no, p.owner_name, p.natures, p.legal_authority,
               c.companyname AS owner_ch_name
        FROM '{PSC.as_posix()}' p LEFT JOIN '{CH.as_posix()}' c ON c.companynumber = p.owner_reg_no
    """).df()
    e = resolve_owners(con, e)
    edges = defaultdict(list)
    for r in e.itertuples(index=False):
        edges[r.owned_number].append({
            "owner_reg_no": _val(r.owner_reg_no), "owner_name": _val(r.owner_name),
            "legal_authority": _val(r.legal_authority), "owner_ch_name": _val(r.owner_ch_name),
            "natures": _list(r.natures), "resolved": bool(r.resolved),
        })
    print(f"{len(e):,} corporate-owner records over {len(edges):,} owned companies")

    # names of every company we might pass through (matched companies and owners)
    need = set(m["company_number"].dropna()) | {x for x in e["owner_reg_no"].dropna()}
    con.register("need", pd.DataFrame({"n": sorted(need)}))
    names = con.sql(f"SELECT c.companynumber, c.companyname FROM '{CH.as_posix()}' c JOIN need ON need.n = c.companynumber").df()
    ch_name = dict(zip(names["companynumber"], names["companyname"]))

    nums = sorted(set(m["company_number"].dropna()))
    res = pd.DataFrame([{"company_number": n, **walk(n, edges, ch_name)} for n in nums])
    out = m.merge(res, on="company_number", how="left")

    # operators with no company stand alone, so every operator has a group
    solo = out["top_key"].isna()
    out.loc[solo, "top_key"] = "operator:" + out.loc[solo, "operator"]
    out.loc[solo, "top_name"] = out.loc[solo, "operator"]
    out.loc[solo, "stop_reason"] = "no_company:" + out.loc[solo, "stage"]
    out["levels"] = out["levels"].fillna(0).astype(int)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    con.register("final_df", out)
    con.execute(f"COPY final_df TO '{OUT.as_posix()}' (FORMAT parquet)")
    print(f"\nWrote {OUT}")
    assert len(out) == len(m)

    # ---- summaries --------------------------------------------------
    con.register("g", out)

    def show(title, sql):
        print(f"\n== {title}")
        con.sql(sql).show(max_width=230, max_rows=40)

    show("Why chains stopped (matched operators; share of in-scope tonnes)", f"""
        SELECT stop_reason, count(*) AS operators, round(sum(tonnes_received) / 1e6, 2) AS tonnes_m,
               round(100 * sum(tonnes_received) / {total}, 1) AS pct_tonnes
        FROM g WHERE company_number IS NOT NULL GROUP BY 1 ORDER BY 3 DESC
    """)
    show("Operators sitting under a parent (levels above the operator's own company)", f"""
        SELECT levels, count(*) AS operators, round(100 * sum(tonnes_received) / {total}, 1) AS pct_tonnes
        FROM g WHERE company_number IS NOT NULL GROUP BY 1 ORDER BY 1
    """)
    show("Largest groups by tonnes received (top 25)", f"""
        SELECT arg_max(top_name, tonnes_received) AS group_top, count(DISTINCT company_number) AS companies, count(*) AS operator_names,
               round(sum(tonnes_received) / 1e6, 2) AS tonnes_m,
               round(100 * sum(tonnes_received) / {total}, 1) AS pct_tonnes,
               any_value(stop_reason) AS stopped_because
        FROM g GROUP BY top_key ORDER BY sum(tonnes_received) DESC LIMIT 25
    """)

    show("Owners where chains stopped at a foreign, non-live or public-body owner (top 20 by tonnes)", """
        SELECT stop_owner, stop_owner_reg, stop_reason, count(*) AS operators,
               round(sum(tonnes_received) / 1e6, 2) AS tonnes_m
        FROM g WHERE stop_reason IN ('uk_owner_not_live', 'foreign_owner', 'public_body_owner')
        GROUP BY 1, 2, 3 ORDER BY 5 DESC LIMIT 20
    """)

    lvl = []
    for label, key in [("Operator name", "operator"), ("Legal entity (company number)", None), ("Ultimate parent group", "top_key")]:
        if key is None:
            s = out.assign(k=out["company_number"].fillna("operator:" + out["operator"])).groupby("k")["tonnes_received"].sum()
        else:
            s = out.groupby(key)["tonnes_received"].sum()
        n, t1, t5, t10 = top_shares(s, total)
        lvl.append((label, n, f"{t1:.1%}", f"{t5:.1%}", f"{t10:.1%}"))
    print("\n== Concentration of tonnes received at three levels")
    print(pd.DataFrame(lvl, columns=["Level", "Units", "Top 1", "Top 5", "Top 10"]).to_string(index=False))

    show("Chains for the 15 largest operators: check these against Companies House", """
        SELECT operator, round(tonnes_received / 1e6, 2) AS tonnes_m, stop_reason, path
        FROM g WHERE company_number IS NOT NULL ORDER BY tonnes_received DESC LIMIT 15
    """)
    show("Members of the 8 largest groups (up to 6 operator names each)", f"""
        WITH big AS (
            SELECT top_key FROM g GROUP BY 1 ORDER BY sum(tonnes_received) DESC LIMIT 8)
        SELECT any_value(top_name) AS group_top, count(*) AS operator_names,
               array_to_string(list(operator ORDER BY tonnes_received DESC)[1:6], ' | ') AS members
        FROM g WHERE top_key IN (SELECT top_key FROM big) GROUP BY top_key ORDER BY sum(tonnes_received) DESC
    """)
    con.unregister("g")


if __name__ == "__main__":
    main()
