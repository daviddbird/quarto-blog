#!/usr/bin/env python3
"""
Phase 5: validate company donors against Companies House and enrich them.

Reads   data/interim/party_funding/donations_resolved.parquet   (from donors.py)
        data/interim/companies_house/companies.parquet           (from src/companies_house/load.py)
Writes  data/interim/party_funding/company_donors.parquet        (one row per donor key)

Population: accepted donations to political parties from donors whose status is
Company or Limited Liability Partnership (same filters as concentration.py;
--register picks the register). One row per donor_key_final.

Each donor is put in ONE match_status:

  reg_found_name_agrees            the registration number exists in the snapshot
                                   and the names agree (similarity >= --agree)
  reg_found_name_weak              number exists, names partly agree (>= --weak)
  reg_found_name_differs           number exists but the names disagree: a rename,
                                   or the wrong number. NOT trusted automatically
  reg_not_found_name_match_unique  number not in the snapshot, but exactly one live
                                   company has this name: likely a mistyped number
                                   (regno_edit_distance shows how close)
  reg_not_found_name_match_ambiguous   number not found, several companies share the name
  reg_not_found_no_match           number not found and no company has the name:
                                   probably DISSOLVED (the snapshot holds live
                                   companies only), or a name change
  no_reg_name_match_unique / _ambiguous / no_reg_no_match
                                   the same three outcomes for donors with no
                                   registration number

Names are compared after the same normalisation as donors.py (case, punctuation,
legal suffixes, leading 'the'), against the company's current name and up to ten
previous names.

company_key = 'ch:<number>' when the donor is trusted to a company (names agree or
weak, or a unique name match), otherwise the donor_key. Donor keys that collapse
to one company_key were the same company under several numbers or spellings.

Caveats: status, accounts category and SIC codes are as at the snapshot date, not
as at the time of the donation. Incorporation dates do not change.

Run from the repo root:
  python src/party_funding/companies.py
  python src/party_funding/companies.py --register all

Requires: duckdb (rapidfuzz is used for name similarity if installed)
"""

from __future__ import annotations

import argparse
import difflib
import sys
from pathlib import Path

import duckdb

try:
    from rapidfuzz import fuzz

    def similarity(a: str, b: str) -> float:
        return float(fuzz.token_sort_ratio(a, b))

    def set_similarity(a: str, b: str) -> float:
        return float(fuzz.token_set_ratio(a, b))

except ImportError:  # slower, slightly different scores

    def similarity(a: str, b: str) -> float:
        a, b = " ".join(sorted(a.split())), " ".join(sorted(b.split()))
        return 100.0 * difflib.SequenceMatcher(None, a, b).ratio()

    def set_similarity(a: str, b: str) -> float:
        ta, tb = set(a.split()), set(b.split())
        if ta and tb and (ta <= tb or tb <= ta):
            return 100.0
        return similarity(a, b)


def pair_score(a: str, b: str) -> float:
    """Best of: token-sorted ratio, ratio with spaces removed (J.S. vs JS, 5 x 15 vs 5X15),
    and token-subset match minus 5 (KPMG vs KPMG United Kingdom)."""
    return max(
        similarity(a, b),
        similarity(a.replace(" ", ""), b.replace(" ", "")),
        set_similarity(a, b) - 5.0,
    )


def best_score(donor_names, ch_names) -> float:
    d = [x for x in (donor_names or []) if x]
    c = [x for x in ch_names if x]
    if not d or not c:
        return 0.0
    return max(pair_score(a, b) for a in d for b in c)


def _selftest() -> None:
    assert similarity("acme", "acme") == 100.0
    assert similarity("john smith", "smith john") == 100.0
    assert similarity("acme", "zzzz") < 50
    assert best_score(["a b"], ["", "b a"]) == 100.0
    assert best_score([], ["x"]) == 0.0
    assert best_score(["x"], [None, ""]) == 0.0
    assert best_score(["j s bloor services"], ["js bloor services"]) == 100.0
    assert best_score(["5 x 15"], ["5x15"]) == 100.0
    assert best_score(["kpmg"], ["kpmg united kingdom"]) >= 90
    assert best_score(["addison lee"], ["habasco international"]) < 50


MACROS = r"""
CREATE OR REPLACE TEMP MACRO ec_norm(s) AS
    trim(regexp_replace(
         regexp_replace(
         regexp_replace(
         replace(lower(strip_accents(s)), '&', ' and '),
         '[.''’`]', '', 'g'),
         '[^0-9a-z ]+', ' ', 'g'),
         '\s+', ' ', 'g'));
-- edit distance between registration numbers; also tries them with the prefix letters and
-- leading zeros removed, so a number with a digit shifted along (0199179 vs 1991786) is close
CREATE OR REPLACE TEMP MACRO regno_dist(a, b) AS
    least(levenshtein(a, b),
          levenshtein(regexp_replace(a, '^[A-Za-z]*0*', ''), regexp_replace(b, '^[A-Za-z]*0*', '')));
CREATE OR REPLACE TEMP MACRO ec_org_norm(s) AS
    trim(regexp_replace(
         regexp_replace(ec_norm(s), '^the ', ''),
         '( (public limited company|p l c|limited|ltd|plc|llp|llc|lp|inc|incorporated|co|company|corp|corporation|and|the))+$', ''));
"""

PREV_NAME_COLS = [f"previousname_{i}_companyname" for i in range(1, 11)]


def esc(path) -> str:
    return str(path).replace("'", "''")


def step(con, name: str, sql: str):
    try:
        return con.execute(sql)
    except Exception as exc:  # report which step failed, then stop
        print(f"\nFAILED at step: {name}\n{exc}\n--- SQL (start) ---\n{sql.strip()[:600]}", file=sys.stderr)
        raise


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dir", default="data/interim/party_funding")
    p.add_argument("--ch", default="data/interim/companies_house/companies.parquet")
    p.add_argument("--register", choices=["Great Britain", "Northern Ireland", "all"], default="Great Britain")
    p.add_argument("--agree", type=float, default=90.0, help="similarity at or above this = names agree")
    p.add_argument("--weak", type=float, default=70.0, help="similarity at or above this = names partly agree")
    p.add_argument("--max-typo", type=int, default=2,
                   help="a name-only match is trusted as a typo when the numbers differ by at most this many edits")
    args = p.parse_args()

    _selftest()
    src = Path(args.dir) / "donations_resolved.parquet"
    ch_path = Path(args.ch)
    dst = Path(args.dir) / "company_donors.parquet"
    for f in (src, ch_path):
        if not f.exists():
            sys.exit(f"{f} not found")

    con = duckdb.connect()
    con.execute(MACROS)
    step(con, "views", f"""
        CREATE VIEW resolved AS SELECT * FROM read_parquet('{esc(src)}');
        CREATE VIEW ch AS SELECT * FROM read_parquet('{esc(ch_path)}');
    """)
    snap = con.execute("SELECT max(snapshot_date), count(*) FROM ch").fetchone()
    print(f"Companies House snapshot {snap[0]}: {snap[1]:,} live companies")

    reg_filter = "" if args.register == "all" else f"AND register_name = '{args.register}'"
    step(con, "donors", f"""
        CREATE TABLE donors AS
        SELECT donor_key_final AS donor_key,
               arg_max(donor_name, value_gbp)                    AS example_name,
               list(DISTINCT ec_org_norm(donor_name))            AS name_norms,
               min(donation_date)                                AS first_donation,
               max(donation_date)                                AS last_donation,
               count(*)                                          AS gifts,
               CAST(sum(value_gbp) AS DOUBLE)                    AS total_gbp,
               count(DISTINCT regulated_entity_id)               AS parties,
               arg_max(reg_no_clean, value_gbp)
                   FILTER (WHERE reg_no_format IN ('numeric', 'prefixed')) AS reg_no,
               count(DISTINCT reg_no_clean)
                   FILTER (WHERE reg_no_format IN ('numeric', 'prefixed')) AS n_reg_numbers
        FROM resolved
        WHERE is_accepted_donation AND regulated_entity_type = 'Political Party' {reg_filter}
          AND donor_status IN ('Company', 'Limited Liability Partnership')
          AND donor_key_final IS NOT NULL
        GROUP BY donor_key_final
    """)
    n_donors, total = con.execute("SELECT count(*), sum(total_gbp) FROM donors").fetchone()
    print(f"Company donors in scope ({args.register}): {n_donors:,} keys, GBP {total:,.0f}")

    # 1. exact registration-number matches
    step(con, "exact matches", """
        CREATE TABLE exact AS
        SELECT d.donor_key, c.companynumber AS ch_number
        FROM donors d JOIN ch c ON c.companynumber = d.reg_no
    """)

    # 2. name agreement for exact matches (current and previous names)
    prev = ", ".join(f"ec_org_norm(c.{col})" for col in PREV_NAME_COLS)
    rows = step(con, "name inputs", f"""
        SELECT e.donor_key, d.name_norms, ec_org_norm(c.companyname), {prev}
        FROM exact e
        JOIN donors d ON d.donor_key = e.donor_key
        JOIN ch c ON c.companynumber = e.ch_number
    """).fetchall()
    scores = [(r[0], best_score(r[1], list(r[2:]))) for r in rows]
    con.execute("CREATE TABLE name_scores (donor_key VARCHAR, name_score DOUBLE)")
    if scores:
        con.executemany("INSERT INTO name_scores VALUES (?, ?)", scores)
    print(f"Scored name agreement for {len(scores):,} donors with a registration number found")

    # 3. name-only candidates for donors whose number was not found or is missing
    step(con, "donor names", """
        CREATE TABLE donor_names AS
        SELECT DISTINCT unnest(name_norms) AS norm
        FROM donors WHERE donor_key NOT IN (SELECT donor_key FROM exact)
    """)
    union = " UNION ALL ".join(
        ["SELECT companynumber, ec_org_norm(companyname) AS norm FROM ch"]
        + [
            f"SELECT companynumber, ec_org_norm({col}) FROM ch WHERE nullif(trim({col}), '') IS NOT NULL"
            for col in PREV_NAME_COLS
        ]
    )
    step(con, "ch name hits", f"""
        CREATE TABLE ch_hits AS
        SELECT companynumber, norm FROM ({union})
        WHERE norm IS NOT NULL AND norm <> '' AND norm IN (SELECT norm FROM donor_names)
    """)
    step(con, "candidates", """
        CREATE TABLE cands AS
        WITH dn AS (
            SELECT donor_key, last_donation, unnest(name_norms) AS norm
            FROM donors WHERE donor_key NOT IN (SELECT donor_key FROM exact)
        ),
        j AS (
            SELECT dn.donor_key, dn.last_donation, h.companynumber,
                   CAST(try_strptime(c.incorporationdate, '%d/%m/%Y') AS DATE) AS inc
            FROM dn
            JOIN ch_hits h ON h.norm = dn.norm
            JOIN ch c ON c.companynumber = h.companynumber
        )
        -- a company incorporated AFTER the donor's last gift cannot be the donor
        -- (a later company that reused the name), so those candidates are dropped
        SELECT donor_key,
               count(DISTINCT companynumber) FILTER (WHERE inc IS NULL OR inc <= last_donation) AS n_cands,
               min(companynumber)            FILTER (WHERE inc IS NULL OR inc <= last_donation) AS cand_number,
               count(DISTINCT companynumber) FILTER (WHERE inc > last_donation)                 AS n_too_late
        FROM j
        GROUP BY donor_key
    """)

    # 4. assemble, enrich, derive
    step(con, "assemble", f"""
        CREATE TABLE company_donors AS
        WITH base AS (
            SELECT d.*, e.ch_number AS exact_number, s.name_score, c.n_cands, c.cand_number
            FROM donors d
            LEFT JOIN exact e       ON e.donor_key = d.donor_key
            LEFT JOIN name_scores s ON s.donor_key = d.donor_key
            LEFT JOIN cands c       ON c.donor_key = d.donor_key
        ),
        st AS (
            SELECT *,
                CASE
                    WHEN exact_number IS NOT NULL THEN
                        CASE WHEN name_score >= {args.agree} THEN 'reg_found_name_agrees'
                             WHEN name_score >= {args.weak}  THEN 'reg_found_name_weak'
                             ELSE 'reg_found_name_differs' END
                    WHEN reg_no IS NOT NULL THEN
                        CASE WHEN n_cands = 1 AND regno_dist(reg_no, cand_number) <= {args.max_typo}
                                  THEN 'reg_not_found_name_match_unique'
                             WHEN n_cands = 1 THEN 'reg_not_found_name_match_far'
                             WHEN n_cands > 1 THEN 'reg_not_found_name_match_ambiguous'
                             ELSE 'reg_not_found_no_match' END
                    ELSE
                        CASE WHEN n_cands = 1 THEN 'no_reg_name_match_unique'
                             WHEN n_cands > 1 THEN 'no_reg_name_match_ambiguous'
                             ELSE 'no_reg_no_match' END
                END AS match_status
            FROM base
        ),
        tr AS (
            SELECT *,
                CASE
                    WHEN match_status IN ('reg_found_name_agrees', 'reg_found_name_weak') THEN exact_number
                    WHEN match_status IN ('reg_not_found_name_match_unique', 'no_reg_name_match_unique') THEN cand_number
                END AS trusted_number
            FROM st
        )
        SELECT tr.* EXCLUDE (name_norms),
               CASE WHEN reg_no IS NOT NULL AND cand_number IS NOT NULL
                    THEN regno_dist(reg_no, cand_number) END AS regno_edit_distance,
               c.companyname                  AS ch_name,
               c.companystatus                AS ch_status,
               c.companycategory              AS ch_category,
               CAST(try_strptime(c.incorporationdate, '%d/%m/%Y') AS DATE) AS incorporation_date,
               c.siccode_sictext_1            AS sic_text_1,
               c.siccode_sictext_2            AS sic_text_2,
               c.accounts_accountcategory     AS accounts_category,
               c.regaddress_postcode          AS ch_postcode,
               regexp_extract(c.siccode_sictext_1, '^[0-9]+', 0) AS sic1_code,
               CASE WHEN tr.trusted_number IS NOT NULL THEN 'ch:' || tr.trusted_number
                    ELSE tr.donor_key END     AS company_key
        FROM tr
        LEFT JOIN ch c ON c.companynumber = tr.trusted_number
    """)
    step(con, "derived", """
        ALTER TABLE company_donors ADD COLUMN days_inc_to_first_gift BIGINT;
        UPDATE company_donors
           SET days_inc_to_first_gift = date_diff('day', incorporation_date, first_donation)
         WHERE incorporation_date IS NOT NULL AND first_donation IS NOT NULL;
    """)
    assert con.execute("SELECT count(*) FROM company_donors").fetchone()[0] == n_donors, "row count changed"
    con.execute(f"COPY (SELECT * FROM company_donors) TO '{esc(dst)}' (FORMAT parquet)")
    print(f"\nWrote {dst}")

    # ---- summaries -----------------------------------------------------
    def show(title, sql):
        print(f"\n== {title}")
        con.sql(sql).show(max_width=220, max_rows=30)

    show("Match status (by donor key and by value)", """
        SELECT match_status, count(*) AS donors,
               round(sum(total_gbp) / 1e6, 2) AS total_m,
               round(100 * sum(total_gbp) / sum(sum(total_gbp)) OVER (), 1) AS pct_value
        FROM company_donors GROUP BY 1 ORDER BY total_m DESC
    """)
    show("Do duplicate keys collapse? (donor keys vs companies after matching)", """
        SELECT count(*) AS donor_keys, count(DISTINCT company_key) AS company_keys,
               count(*) FILTER (WHERE trusted_number IS NOT NULL) AS keys_trusted_to_a_company
        FROM company_donors
    """)
    show("Number exists but names DIFFER: renames or wrong numbers? (top 15 by value)", """
        SELECT example_name, ch_name_found, round(name_score) AS score, round(total_gbp) AS total_gbp, reg_no
        FROM (
            SELECT cd.*, c.companyname AS ch_name_found
            FROM company_donors cd JOIN ch c ON c.companynumber = cd.exact_number
            WHERE match_status = 'reg_found_name_differs'
        ) ORDER BY total_gbp DESC LIMIT 15
    """)
    show("Number exists, names only partly agree (top 10 by value)", """
        SELECT example_name, ch_name, round(name_score) AS score, round(total_gbp) AS total_gbp
        FROM company_donors WHERE match_status = 'reg_found_name_weak'
        ORDER BY total_gbp DESC LIMIT 10
    """)
    show("Number not found but ONE company has the name: likely typos (top 15 by value)", """
        SELECT example_name, reg_no, cand_number AS name_match_number, regno_edit_distance AS edit_dist,
               round(total_gbp) AS total_gbp
        FROM company_donors WHERE match_status = 'reg_not_found_name_match_unique'
        ORDER BY total_gbp DESC LIMIT 15
    """)
    show("Number not found, no name match: probably dissolved (top 15 by value)", """
        SELECT example_name, reg_no, round(total_gbp) AS total_gbp, last_donation
        FROM company_donors WHERE match_status = 'reg_not_found_no_match'
        ORDER BY total_gbp DESC LIMIT 15
    """)
    show("Trusted company matches: accounts category (value, as at snapshot)", """
        SELECT accounts_category, count(*) AS donors, round(sum(total_gbp) / 1e6, 2) AS total_m
        FROM company_donors WHERE trusted_number IS NOT NULL
        GROUP BY 1 ORDER BY total_m DESC LIMIT 12
    """)
    show("Trusted company matches: company age at first gift", """
        SELECT CASE WHEN days_inc_to_first_gift < 0 THEN '0 incorporated after first gift (check)'
                    WHEN days_inc_to_first_gift <= 365 THEN '1 under 1 year'
                    WHEN days_inc_to_first_gift <= 1095 THEN '2 1 to 3 years'
                    WHEN days_inc_to_first_gift <= 3650 THEN '3 3 to 10 years'
                    ELSE '4 over 10 years' END AS age_at_first_gift,
               count(*) AS donors, round(sum(total_gbp) / 1e6, 2) AS total_m
        FROM company_donors WHERE trusted_number IS NOT NULL AND days_inc_to_first_gift IS NOT NULL
        GROUP BY 1 ORDER BY 1
    """)
    show("Number not found, ONE same-name company but the numbers are far apart: NOT trusted (top 15)", """
        SELECT example_name, reg_no, cand_number AS name_match_number, regno_edit_distance AS edit_dist,
               round(total_gbp) AS total_gbp
        FROM company_donors WHERE match_status = 'reg_not_found_name_match_far'
        ORDER BY total_gbp DESC LIMIT 15
    """)
    show("Trusted matches incorporated AFTER the first gift, by status (should be small)", """
        SELECT match_status, count(*) AS donors, round(sum(total_gbp)) AS total_gbp
        FROM company_donors
        WHERE trusted_number IS NOT NULL AND days_inc_to_first_gift < 0
        GROUP BY 1 ORDER BY 3 DESC
    """)
    show("The few exact matches incorporated AFTER the first gift: look at each", """
        SELECT example_name, reg_no, ch_name, incorporation_date, first_donation, round(total_gbp) AS total_gbp
        FROM company_donors
        WHERE trusted_number IS NOT NULL AND days_inc_to_first_gift < 0
        ORDER BY total_gbp DESC
    """)
    show("Concentration of company donations: by donor key vs by matched company", """
        WITH k AS (SELECT donor_key AS k, sum(total_gbp) AS v FROM company_donors GROUP BY 1),
             c AS (SELECT company_key AS k, sum(total_gbp) AS v FROM company_donors GROUP BY 1),
        r AS (
            SELECT 'by donor key' AS basis, count(*) AS donors, sum(v) AS total,
                   sum(v) FILTER (WHERE rn = 1) AS top1,
                   sum(v) FILTER (WHERE rn <= 10) AS top10
            FROM (SELECT v, row_number() OVER (ORDER BY v DESC) AS rn FROM k)
            UNION ALL
            SELECT 'by matched company', count(*), sum(v),
                   sum(v) FILTER (WHERE rn = 1), sum(v) FILTER (WHERE rn <= 10)
            FROM (SELECT v, row_number() OVER (ORDER BY v DESC) AS rn FROM c)
        )
        SELECT basis, donors, round(100 * top1 / total, 1) AS top1_pct, round(100 * top10 / total, 1) AS top10_pct
        FROM r
    """)
    show("Trusted matches incorporated within a year of their first gift (top 15 by value)", """
        SELECT example_name, incorporation_date, first_donation, parties, round(total_gbp) AS total_gbp,
               accounts_category
        FROM company_donors
        WHERE trusted_number IS NOT NULL AND days_inc_to_first_gift BETWEEN 0 AND 365
        ORDER BY total_gbp DESC LIMIT 15
    """)
    show("Trusted matches: SIC division by value (top 15)", """
        SELECT substr(sic1_code, 1, 2) AS sic_division, arg_max(sic_text_1, total_gbp) AS example_sic_text,
               count(*) AS donors, round(sum(total_gbp) / 1e6, 2) AS total_m
        FROM company_donors WHERE trusted_number IS NOT NULL
        GROUP BY 1 ORDER BY total_m DESC LIMIT 15
    """)
    con.close()


if __name__ == "__main__":
    main()
