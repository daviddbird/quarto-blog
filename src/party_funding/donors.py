#!/usr/bin/env python3
"""
Phase 3 (v1.4): resolve donors to a stable donor_key.

DonorId from the Electoral Commission cannot be used: it behaves like a
per-record ID for many donors (e.g. one donor with 415 IDs over 415 rows).

Reads   data/interim/party_funding/donations_clean.parquet
Writes  data/interim/party_funding/donations_resolved.parquet
        data/labels/party_funding/donor_review_top.csv         (for manual review)
        data/labels/party_funding/donor_merge_suggestions.csv  (middle-initial variants)

Key rules, in order of strength (donor_key_basis):
  reg_no        row has a numeric/prefixed company registration number
                  -> 'reg:<number>'
  name_via_reg  row has no number, but its normalised name (non-individual)
                maps to exactly one registration number elsewhere in the data
                  -> 'reg:<that number>'
  name          otherwise: 'name:ind:<normalised name>' for individuals,
                'name:org:<normalised name>' for everything else

Middle initials (individuals only): the published data has no postcodes for
individuals, so there is no address evidence and these are NOT merged
automatically. Keys that are identical once single-letter tokens are dropped
('david sainsbury' / 'david j sainsbury') are listed in
donor_merge_suggestions.csv, largest first, with evidence columns:
  shared_parties     recipient parties that both variants gave to
  initials_conflict  the group holds incompatible initials ('peter j wood' vs
                     'peter k wood'), which cannot all be the same person
Review the large ones and copy accepted rows into donor_merges.csv (extra
columns are ignored).

Known weakness: registration numbers in the source are sometimes mistyped or
truncated, so one entity can end up under several 'reg:' keys. The typo-pair
diagnostic below lists these. Companies House validation will repair them
later; for the biggest donors, use manual merges.

Manual lineage/merge decisions live in every file matching
  data/labels/party_funding/donor_merges*.csv   (columns: donor_key, merge_into)
and are applied one hop only, giving donor_key_final. Use donor_key_final
for analysis. Copy rows you want to merge from donor_review_top.csv or
donor_merge_suggestions.csv.

Suggested split, so personal data stays out of the repository:
  donor_merges.csv              organisations only (tracked in git)
  donor_merges_individuals.csv  individuals ('name:ind:...' keys), gitignored
The review and suggestion CSVs contain donor names too and are gitignored.

Run from the repo root:
  python src/party_funding/donors.py

Requires: duckdb
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

import duckdb

# --------------------------------------------------------------------------
# Name normalisation (pure Python so it can be tested)
# --------------------------------------------------------------------------
PEER_TITLES = {"lord", "lady", "baroness", "baron"}
HONORIFICS = PEER_TITLES | {
    "mr", "mrs", "ms", "miss", "mx", "dr", "prof", "professor", "sir", "dame",
    "rt", "hon", "the", "rev", "revd", "cllr", "mp", "msp", "mep",
}
LEGAL_SUFFIXES = {
    "limited", "ltd", "plc", "llp", "llc", "lp", "inc", "incorporated",
    "co", "company", "corp", "corporation", "and", "the",
}
_ACRONYM_PAREN = re.compile(r"\(\s*([A-Z]{2,6})\s*\)")
_PUNCT_DROP = re.compile(r"[.'’`]")
_PUNCT_SPACE = re.compile(r"[^0-9a-z ]+")
_WS = re.compile(r"\s+")
_SKIP_WORDS = {"of", "and", "the", "for"}


def _drop_acronym_parens(s: str) -> str:
    """Remove '(CWU)'-style acronyms, but only when the letters are a
    subsequence of the initials of the preceding words. '(LEEDS)' stays."""

    def repl(m: re.Match) -> str:
        acro = m.group(1)
        words = re.findall(r"[A-Za-z]+", s[: m.start()])
        initials = iter(w[0].upper() for w in words if w.lower() not in _SKIP_WORDS)
        return " " if all(ch in initials for ch in acro) else m.group(0)

    return _ACRONYM_PAREN.sub(repl, s)


def normalise_name(name, status=None):
    if name is None:
        return None
    s = unicodedata.normalize("NFKD", name)
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).strip()
    s = _drop_acronym_parens(s)
    s = s.casefold().replace("&", " and ")
    s = _PUNCT_DROP.sub("", s)
    s = _PUNCT_SPACE.sub(" ", s)
    original = _WS.sub(" ", s).strip().split(" ")
    tokens = list(original)
    if status == "Individual":
        peer = False
        while tokens and tokens[0] in HONORIFICS:
            if tokens[0] in PEER_TITLES:
                peer = True
            tokens.pop(0)
        # peerage territorial designation: 'Lord David Sainsbury of Turville'
        if peer and "of" in tokens:
            tokens = tokens[: tokens.index("of")]
    else:
        if tokens and tokens[0] == "the":
            tokens.pop(0)
        while tokens and tokens[-1] in LEGAL_SUFFIXES:
            tokens.pop()
    return " ".join(tokens or original)


# --------------------------------------------------------------------------
# Middle-initial variants (suggestions only)
# --------------------------------------------------------------------------
def strip_initials(norm: str) -> str:
    """Drop single-letter tokens, but only if at least two real tokens remain."""
    tokens = norm.split()
    if len(tokens) < 3:
        return norm
    kept = [t for t in tokens if len(t) > 1]
    return " ".join(kept) if len(kept) >= 2 else norm


def initials_of(norm: str) -> tuple:
    tokens = norm.split()
    if len(tokens) < 3 or len([t for t in tokens if len(t) > 1]) < 2:
        return ()
    return tuple(t for t in tokens if len(t) == 1)


def _compatible(a: tuple, b: tuple) -> bool:
    n = min(len(a), len(b))
    return a[:n] == b[:n]


def plan_initial_suggestions(people):
    """people: dicts with key, norm, gbp, parties (set).

    Within each group of individuals whose names match once initials are
    ignored, the largest key is the anchor and every other key becomes a
    suggestion to merge into it, labelled with the evidence available.
    """
    groups = defaultdict(list)
    for p in people:
        groups[strip_initials(p["norm"])].append(p)

    out = []
    for members in groups.values():
        if len(members) < 2:
            continue
        members.sort(key=lambda p: (-p["gbp"], p["key"]))
        anchor = members[0]
        seqs = [initials_of(m["norm"]) for m in members]
        conflict = any(
            not _compatible(seqs[i], seqs[j])
            for i in range(len(seqs))
            for j in range(i + 1, len(seqs))
        )
        for m in members[1:]:
            out.append(
                {
                    "donor_key": m["key"],
                    "merge_into": anchor["key"],
                    "candidate_name": m["norm"],
                    "anchor_name": anchor["norm"],
                    "candidate_gbp": round(m["gbp"], 2),
                    "anchor_gbp": round(anchor["gbp"], 2),
                    "shared_parties": len(anchor["parties"] & m["parties"]),
                    "initials_conflict": conflict,
                    "group_size": len(members),
                }
            )
    out.sort(key=lambda s: (-s["candidate_gbp"], s["donor_key"]))
    return out


def _selftest() -> None:
    n = normalise_name
    assert n("Lord John Sainsbury", "Individual") == "john sainsbury"
    assert n(" Christopher Harborne", "Individual") == "christopher harborne"
    assert n("Lord David Sainsbury of Turville", "Individual") == "david sainsbury"
    assert n("Lord David Sainsbury", "Individual") == "david sainsbury"
    assert n("Communication Workers Union (CWU)", "Trade Union") == "communication workers union"
    assert n("Union of Shop, Distributive and Allied Workers", "Trade Union") == n(
        "Union of Shop Distributive and Allied Workers", "Trade Union"
    )
    assert n("THE PHOENIX PARTNERSHIP (LEEDS) LTD", "Company") == "phoenix partnership leeds"
    assert n("Smith & Co. Ltd", "Company") == "smith"
    assert n("Association of Conservative Clubs Limited (The)", "Company") == n(
        "The Association of Conservative Clubs Limited", "Company"
    )
    assert n("HEREFORD AND COUNTY LIBERAL CLUB COMPANY LIMITED(THE)", "Company") == n(
        "Hereford & County Liberal Club Co Ltd", "Company"
    )
    assert n(None) is None

    assert strip_initials("christopher c s harborne") == "christopher harborne"
    assert strip_initials("michael farmer") == "michael farmer"
    assert strip_initials("j k rowling") == "j k rowling"
    people = [
        dict(key="k1", norm="david sainsbury", gbp=32.0, parties={1, 2}),
        dict(key="k2", norm="david j sainsbury", gbp=16.0, parties={2}),
        dict(key="k3", norm="peter wood", gbp=5.0, parties={1}),
        dict(key="k4", norm="peter j wood", gbp=2.0, parties={1}),
        dict(key="k5", norm="peter k wood", gbp=1.0, parties={1}),
        dict(key="k6", norm="christopher harborne", gbp=20.0, parties={3}),
        dict(key="k7", norm="christopher c harborne", gbp=5.0, parties={3}),
        dict(key="k8", norm="christopher c s harborne", gbp=1.0, parties={4}),
    ]
    got = {s["donor_key"]: (s["merge_into"], s["shared_parties"], s["initials_conflict"])
           for s in plan_initial_suggestions(people)}
    assert got == {
        "k2": ("k1", 1, False),
        "k4": ("k3", 1, True),
        "k5": ("k3", 1, True),
        "k7": ("k6", 1, False),
        "k8": ("k6", 0, False),
    }, got


# --------------------------------------------------------------------------
# SQL
# --------------------------------------------------------------------------
RESOLVE_SQL = """
CREATE OR REPLACE TABLE resolved_base AS
WITH j AS (
    SELECT c.*, m.donor_name_norm
    FROM clean c
    LEFT JOIN name_map m
      ON c.donor_name   IS NOT DISTINCT FROM m.donor_name
     AND c.donor_status IS NOT DISTINCT FROM m.donor_status
),
n2r AS (
    SELECT donor_name_norm, min(reg_no_clean) AS reg_no_via_name
    FROM j
    WHERE reg_no_format IN ('numeric', 'prefixed')
      AND donor_status <> 'Individual'
      AND donor_name_norm <> ''
    GROUP BY 1
    HAVING count(DISTINCT reg_no_clean) = 1
)
SELECT j.*,
    CASE
        WHEN j.donor_name IS NULL THEN NULL
        WHEN j.reg_no_format IN ('numeric', 'prefixed') THEN 'reg:' || j.reg_no_clean
        WHEN n2r.reg_no_via_name IS NOT NULL
             AND j.donor_status IS DISTINCT FROM 'Individual'
            THEN 'reg:' || n2r.reg_no_via_name
        ELSE 'name:' ||
             CASE WHEN j.donor_status = 'Individual' THEN 'ind:' ELSE 'org:' END ||
             j.donor_name_norm
    END AS donor_key,
    CASE
        WHEN j.donor_name IS NULL THEN NULL
        WHEN j.reg_no_format IN ('numeric', 'prefixed') THEN 'reg_no'
        WHEN n2r.reg_no_via_name IS NOT NULL
             AND j.donor_status IS DISTINCT FROM 'Individual'
            THEN 'name_via_reg'
        ELSE 'name'
    END AS donor_key_basis
FROM j
LEFT JOIN n2r ON j.donor_name_norm = n2r.donor_name_norm
"""

DONOR_RANK_SQL = """
CREATE OR REPLACE TABLE donor_rank AS
WITH g AS (
    SELECT donor_key_final                                   AS donor_key,
           arg_max(donor_name, value_gbp)                    AS example_name,
           count(DISTINCT donor_name)                        AS raw_names,
           left(string_agg(DISTINCT donor_name, ' | '), 300) AS name_variants,
           count(DISTINCT regulated_entity_name)             AS recipients,
           count(*)                                          AS rows,
           sum(value_gbp)                                    AS total_gbp
    FROM resolved
    WHERE is_accepted_donation AND regulated_entity_type = 'Political Party'
      AND donor_key_final IS NOT NULL
    GROUP BY donor_key_final
)
SELECT row_number() OVER (ORDER BY total_gbp DESC) AS donor_rank,
       *,
       round(100.0 * sum(total_gbp) OVER (
                 ORDER BY total_gbp DESC
                 ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
             / sum(total_gbp) OVER (), 1) AS cum_pct
FROM g
"""

SUMMARIES = [
    (
        "Donor counts (accepted donations)",
        """
        SELECT count(DISTINCT donor_name)       AS raw_names,
               count(DISTINCT donor_name_norm)  AS normalised_names,
               count(DISTINCT donor_key_final)  AS donor_keys,
               count(DISTINCT donor_id)         AS donor_ids,
               count(*) FILTER (WHERE donor_name IS NULL) AS rows_without_name
        FROM resolved WHERE is_accepted_donation
        """,
    ),
    (
        "How rows were keyed (accepted donations)",
        """
        SELECT donor_key_basis, count(*) AS rows, sum(value_gbp) AS total_gbp
        FROM resolved WHERE is_accepted_donation
        GROUP BY 1 ORDER BY rows DESC
        """,
    ),
    (
        "Postcode availability by donor status (accepted donations)",
        """
        SELECT donor_status, count(*) AS rows,
               round(100.0 * count(postcode) / count(*), 1) AS pct_with_postcode
        FROM resolved WHERE is_accepted_donation
        GROUP BY 1 ORDER BY rows DESC
        """,
    ),
    (
        "Registration numbers vs names (accepted donations)",
        """
        WITH per_reg AS (
            SELECT reg_no_clean,
                   count(DISTINCT donor_name)      AS n_raw,
                   count(DISTINCT donor_name_norm) AS n_norm
            FROM resolved
            WHERE is_accepted_donation AND reg_no_format IN ('numeric', 'prefixed')
            GROUP BY 1
        )
        SELECT count(*) AS reg_numbers,
               count(*) FILTER (WHERE n_raw  > 1) AS with_several_raw_names,
               count(*) FILTER (WHERE n_norm > 1) AS still_several_after_normalising
        FROM per_reg
        """,
    ),
    (
        "Reg-number pairs under one name that look like typos or truncations (edit distance <= 2)",
        """
        WITH pairs AS (
            SELECT DISTINCT donor_name_norm, reg_no_clean
            FROM resolved
            WHERE is_accepted_donation AND reg_no_format IN ('numeric', 'prefixed')
        )
        SELECT a.donor_name_norm, a.reg_no_clean AS reg_a, b.reg_no_clean AS reg_b,
               levenshtein(a.reg_no_clean, b.reg_no_clean) AS dist,
               count(*) OVER () AS total_pairs
        FROM pairs a
        JOIN pairs b ON a.donor_name_norm = b.donor_name_norm
                    AND a.reg_no_clean < b.reg_no_clean
        WHERE levenshtein(a.reg_no_clean, b.reg_no_clean) <= 2
        ORDER BY a.donor_name_norm LIMIT 15
        """,
    ),
    (
        "Top 20 donors to parties (donor_key_final)",
        """
        SELECT donor_rank, example_name, raw_names, recipients, rows, total_gbp, cum_pct
        FROM donor_rank ORDER BY donor_rank LIMIT 20
        """,
    ),
]


def esc(path: Path) -> str:
    return str(path).replace("'", "''")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dir", default="data/interim/party_funding")
    p.add_argument("--labels-dir", default="data/labels/party_funding")
    p.add_argument("--review-n", type=int, default=300, help="rows in the manual review CSV")
    args = p.parse_args()

    _selftest()

    src = Path(args.dir) / "donations_clean.parquet"
    dst = Path(args.dir) / "donations_resolved.parquet"
    labels_dir = Path(args.labels_dir)
    labels_dir.mkdir(parents=True, exist_ok=True)
    if not src.exists():
        sys.exit(f"{src} not found: run clean.py first")

    con = duckdb.connect()
    con.execute(f"CREATE TABLE clean AS SELECT * FROM read_parquet('{esc(src)}')")
    n_in = con.execute("SELECT count(*) FROM clean").fetchone()[0]

    # name -> normalised name, computed once per distinct (name, status)
    pairs = con.execute(
        "SELECT DISTINCT donor_name, donor_status FROM clean WHERE donor_name IS NOT NULL"
    ).fetchall()
    con.execute("CREATE TABLE name_map (donor_name VARCHAR, donor_status VARCHAR, donor_name_norm VARCHAR)")
    con.executemany(
        "INSERT INTO name_map VALUES (?, ?, ?)",
        [(name, status, normalise_name(name, status)) for name, status in pairs],
    )

    con.execute(RESOLVE_SQL)

    # --- individuals: same name apart from middle initials (suggestions) --
    people_rows = con.execute(
        """
        SELECT donor_key,
               min(donor_name_norm) AS norm,
               coalesce(sum(value_gbp) FILTER (WHERE is_accepted_donation), 0) AS gbp,
               list(DISTINCT regulated_entity_id) FILTER (WHERE is_accepted_donation) AS parties
        FROM resolved_base
        WHERE donor_key LIKE 'name:ind:%'
        GROUP BY donor_key
        """
    ).fetchall()
    people = [
        {"key": k, "norm": nm, "gbp": float(g), "parties": {x for x in (pt or []) if x is not None}}
        for k, nm, g, pt in people_rows
        if nm
    ]
    suggestions = plan_initial_suggestions(people)
    sugg_path = labels_dir / "donor_merge_suggestions.csv"
    cols = ["donor_key", "merge_into", "candidate_name", "anchor_name", "candidate_gbp",
            "anchor_gbp", "shared_parties", "initials_conflict", "group_size"]
    with open(sugg_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(suggestions)
    n_conf = sum(1 for s in suggestions if s["initials_conflict"])
    print(
        f"Initial variants: {len(suggestions)} suggestions written to {sugg_path} "
        f"({n_conf} flagged initials_conflict). Largest 15:"
    )
    for s in suggestions[:15]:
        print(
            f"  GBP {s['candidate_gbp']:>12,.0f}  {s['candidate_name']:<28} -> "
            f"{s['anchor_name']:<22} shared_parties={s['shared_parties']} "
            f"conflict={s['initials_conflict']}"
        )

    # --- manual merges (optional, one hop) --------------------------------
    merge_files = sorted(labels_dir.glob("donor_merges*.csv"))
    if merge_files:
        file_list = ", ".join("'" + esc(f) + "'" for f in merge_files)
        con.execute(
            f"""
            CREATE TABLE merges AS
            SELECT trim(donor_key) AS donor_key, trim(merge_into) AS merge_into
            FROM read_csv([{file_list}], all_varchar = true, header = true, union_by_name = true)
            WHERE nullif(trim(merge_into), '') IS NOT NULL
            """
        )
        per_file = ", ".join(
            f"{f.name} ({max(sum(1 for _ in open(f, encoding='utf-8')) - 1, 0)})" for f in merge_files
        )
        total = con.execute("SELECT count(*) FROM merges").fetchone()[0]
        print(f"\nApplying {total} manual merges from {len(merge_files)} file(s): {per_file}")
    else:
        con.execute("CREATE TABLE merges (donor_key VARCHAR, merge_into VARCHAR)")
    dups = con.execute(
        "SELECT count(*) FROM (SELECT donor_key FROM merges GROUP BY 1 HAVING count(*) > 1)"
    ).fetchone()[0]
    chains = con.execute(
        "SELECT count(*) FROM merges a JOIN merges b ON a.merge_into = b.donor_key"
    ).fetchone()[0]
    if dups or chains:
        sys.exit(f"donor_merges.csv: {dups} duplicated donor_key, {chains} chained merges (one hop only)")

    unmatched = con.execute(
        """
        SELECT donor_key, merge_into FROM (
            SELECT m.donor_key, m.merge_into,
                   (m.donor_key  NOT IN (SELECT DISTINCT donor_key FROM resolved_base
                                         WHERE donor_key IS NOT NULL)) AS bad_source,
                   (m.merge_into NOT IN (SELECT DISTINCT donor_key FROM resolved_base
                                         WHERE donor_key IS NOT NULL)) AS bad_target
            FROM merges m
        ) WHERE bad_source OR bad_target
        """
    ).fetchall()
    if unmatched:
        print(
            f"WARNING: {len(unmatched)} manual merges refer to keys that do not exist "
            "(check for typos). First few:",
            file=sys.stderr,
        )
        for dk, mi in unmatched[:10]:
            print(f"  {dk} -> {mi}", file=sys.stderr)

    con.execute(
        """
        CREATE TABLE resolved AS
        SELECT r.*, coalesce(m.merge_into, r.donor_key) AS donor_key_final
        FROM resolved_base r LEFT JOIN merges m ON r.donor_key = m.donor_key
        """
    )
    n_out = con.execute("SELECT count(*) FROM resolved").fetchone()[0]
    assert n_in == n_out, f"row count changed: {n_in} -> {n_out}"

    con.execute(f"COPY (SELECT * FROM resolved) TO '{esc(dst)}' (FORMAT parquet)")
    print(f"OK: {n_out} rows. Wrote {dst}")

    # manual review list, with cumulative share so you can see where to stop
    con.execute(DONOR_RANK_SQL)
    review = labels_dir / "donor_review_top.csv"
    review_n = int(args.review_n)
    con.execute(
        f"""
        COPY (
            SELECT donor_rank, donor_key, example_name, raw_names, name_variants,
                   recipients, rows, total_gbp, cum_pct, '' AS merge_into
            FROM donor_rank WHERE donor_rank <= {review_n} ORDER BY donor_rank
        ) TO '{esc(review)}' (HEADER, DELIMITER ',')
        """
    )
    cov = con.execute(
        f"SELECT max(cum_pct) FROM donor_rank WHERE donor_rank <= {review_n}"
    ).fetchone()[0]
    print(
        f"Wrote {review}: top {review_n} donors cover {cov}% of accepted party donations.\n"
        "Add rows to donor_merges.csv (organisations, tracked) or donor_merges_individuals.csv "
        "(individuals, kept local), then rerun."
    )

    for title, sql in SUMMARIES:
        print(f"\n== {title}")
        con.sql(sql).show(max_width=220)
    con.close()


if __name__ == "__main__":
    main()
