#!/usr/bin/env python3
"""
Phase 4: donor concentration by party and by party-year.

Reads   data/interim/party_funding/donations_resolved.parquet
Writes  data/interim/party_funding/concentration_party_<tag>.parquet
        data/interim/party_funding/concentration_party_year_<tag>.parquet
        data/interim/party_funding/party_mix_<tag>.parquet
        (<tag> = gb | ni | all, from --register)

Population: accepted donations (is_accepted_donation) to Political Parties,
on the chosen register. Public funds, impermissible/unidentified donors,
returned/forfeited/deferred gifts and the 'not reported individually' totals
are excluded (see clean.py). All units of a party (central and local) are
rolled up to the party via regulated_entity_id.

Concentration is measured per party: each donor's total to that party (by
donor_key_final, so run donors.py and apply manual merges first) as a share
of the party's total.

  top1/top5/top10_share  share of the party's donations from its largest donors
  hhi                    sum of squared donor shares (0 to 1)
  effective_donors       1 / hhi: the number of equal-sized donors that would
                         give the same concentration

Three variants are produced: 'all' (every accepted row), 'excl_aggregated'
(rows with is_aggregation = TRUE removed) and 'excl_associations' (donors with
status Unincorporated Association or Registered Political Party removed, since
many of these are party-affiliated bodies such as council groups, draws
societies and other parties rather than outside donors). The last two are
sensitivity checks on what counts as a donor.

Values are nominal GBP. Shares are unaffected by inflation, but any
over-time GBP comparison needs a CPI adjustment.

Run from the repo root:
  python src/party_funding/concentration.py
  python src/party_funding/concentration.py --register "Northern Ireland"

Requires: duckdb
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import duckdb

REGISTERS = {"Great Britain": "gb", "Northern Ireland": "ni", "all": "all"}

DONOR_GROUP = """
CASE donor_status
    WHEN 'Individual' THEN 'individual'
    WHEN 'Company' THEN 'company'
    WHEN 'Limited Liability Partnership' THEN 'company'
    WHEN 'Trade Union' THEN 'trade_union'
    WHEN 'Unincorporated Association' THEN 'unincorporated_association'
    ELSE 'other'
END
"""


def concentration_sql(pop: str, by_year: bool) -> str:
    year_col = ", donation_year" if by_year else ""
    where = "WHERE donation_year IS NOT NULL" if by_year else ""
    part = "party_id, donation_year" if by_year else "party_id"
    return f"""
    WITH donor_party AS (
        SELECT regulated_entity_id AS party_id{year_col},
               donor_key_final AS donor_key,
               CAST(sum(value_gbp) AS DOUBLE) AS gbp
        FROM {pop}
        {where}
        GROUP BY ALL
    ),
    ranked AS (
        SELECT *,
               row_number() OVER (PARTITION BY {part} ORDER BY gbp DESC, donor_key) AS rnk,
               gbp / sum(gbp) OVER (PARTITION BY {part}) AS share
        FROM donor_party
    )
    SELECT {part},
           sum(gbp)                                      AS total_gbp,
           count(*)                                      AS donors,
           sum(gbp) FILTER (WHERE rnk <= 1)  / sum(gbp)  AS top1_share,
           sum(gbp) FILTER (WHERE rnk <= 5)  / sum(gbp)  AS top5_share,
           sum(gbp) FILTER (WHERE rnk <= 10) / sum(gbp)  AS top10_share,
           sum(share * share)                            AS hhi,
           1 / sum(share * share)                        AS effective_donors
    FROM ranked
    GROUP BY ALL
    """


def share(cond: str) -> str:
    return (
        f"CAST(coalesce(sum(value_gbp) FILTER (WHERE {cond}), 0) AS DOUBLE)"
        " / CAST(sum(value_gbp) AS DOUBLE)"
    )


MIX_SQL = f"""
SELECT regulated_entity_id AS party_id,
       CAST(sum(value_gbp) AS DOUBLE)       AS total_gbp,
       count(*)                             AS gifts,
       count(DISTINCT donor_key_final)      AS donors,
       {share("accounting_unit_name = 'Central Party'")}          AS central_share,
       {share("is_in_kind")}                                      AS in_kind_share,
       {share("coalesce(is_aggregation, FALSE)")}                 AS aggregated_share,
       {share(f"({DONOR_GROUP}) = 'individual'")}                 AS individual_share,
       {share(f"({DONOR_GROUP}) = 'company'")}                    AS company_share,
       {share(f"({DONOR_GROUP}) = 'trade_union'")}                AS trade_union_share,
       {share(f"({DONOR_GROUP}) = 'unincorporated_association'")} AS unincorporated_share,
       {share(f"({DONOR_GROUP}) = 'other'")}                      AS other_share
FROM pop
GROUP BY 1
"""


def esc(path: Path) -> str:
    return str(path).replace("'", "''")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dir", default="data/interim/party_funding")
    p.add_argument("--register", choices=list(REGISTERS), default="Great Britain",
                   help="which register to analyse (default: Great Britain)")
    p.add_argument("--min-total", type=float, default=1_000_000,
                   help="only print parties with at least this much in donations")
    args = p.parse_args()

    tag = REGISTERS[args.register]
    d = Path(args.dir)
    src = d / "donations_resolved.parquet"
    if not src.exists():
        sys.exit(f"{src} not found: run donors.py first")

    con = duckdb.connect()
    con.execute(f"CREATE TABLE resolved AS SELECT * FROM read_parquet('{esc(src)}')")

    print("== Party donations by register (accepted donations, before the register filter)")
    con.sql(
        """
        SELECT coalesce(register_name, '(null)') AS register, count(*) AS rows,
               round(sum(value_gbp) / 1e6, 1) AS total_m
        FROM resolved
        WHERE is_accepted_donation AND regulated_entity_type = 'Political Party'
        GROUP BY 1 ORDER BY rows DESC
        """
    ).show()

    reg_filter = "" if args.register == "all" else f"AND register_name = '{args.register}'"
    base = f"""
        SELECT * FROM resolved
        WHERE is_accepted_donation AND regulated_entity_type = 'Political Party'
          AND donor_key_final IS NOT NULL {reg_filter}
    """
    con.execute(f"CREATE TABLE pop AS {base}")
    con.execute("CREATE TABLE pop_noagg AS SELECT * FROM pop WHERE NOT coalesce(is_aggregation, FALSE)")
    con.execute(
        """
        CREATE TABLE pop_noassoc AS
        SELECT * FROM pop
        WHERE coalesce(donor_status, '') NOT IN ('Unincorporated Association', 'Registered Political Party')
        """
    )
    con.execute(
        """
        CREATE TABLE party_names AS
        SELECT regulated_entity_id AS party_id,
               arg_max(regulated_entity_name, coalesce(donation_date, DATE '1900-01-01')) AS party_name
        FROM resolved WHERE regulated_entity_type = 'Political Party'
        GROUP BY 1
        """
    )

    pop_rows, pop_total, n_parties, n_donors = con.execute(
        "SELECT count(*), sum(value_gbp), count(DISTINCT regulated_entity_id), "
        "count(DISTINCT donor_key_final) FROM pop"
    ).fetchone()
    print(
        f"\nPopulation ({args.register}): {pop_rows} rows, GBP {pop_total:,.0f}, "
        f"{n_parties} parties, {n_donors} donor keys"
    )

    # --- build tables ----------------------------------------------------
    for variant, pop in [
        ("all", "pop"),
        ("excl_aggregated", "pop_noagg"),
        ("excl_associations", "pop_noassoc"),
    ]:
        con.execute(
            f"CREATE TABLE conc_party_{variant} AS "
            f"SELECT '{variant}' AS variant, * FROM ({concentration_sql(pop, False)})"
        )
        con.execute(
            f"CREATE TABLE conc_year_{variant} AS "
            f"SELECT '{variant}' AS variant, * FROM ({concentration_sql(pop, True)})"
        )
    con.execute(
        "CREATE TABLE conc_party AS SELECT * FROM conc_party_all "
        "UNION ALL SELECT * FROM conc_party_excl_aggregated "
        "UNION ALL SELECT * FROM conc_party_excl_associations"
    )
    con.execute(
        "CREATE TABLE conc_year AS SELECT * FROM conc_year_all "
        "UNION ALL SELECT * FROM conc_year_excl_aggregated "
        "UNION ALL SELECT * FROM conc_year_excl_associations"
    )
    con.execute(f"CREATE TABLE mix AS {MIX_SQL}")

    outputs = {
        f"concentration_party_{tag}.parquet": "SELECT n.party_name, c.* FROM conc_party c LEFT JOIN party_names n USING (party_id)",
        f"concentration_party_year_{tag}.parquet": "SELECT n.party_name, c.* FROM conc_year c LEFT JOIN party_names n USING (party_id)",
        f"party_mix_{tag}.parquet": "SELECT n.party_name, m.* FROM mix m LEFT JOIN party_names n USING (party_id)",
    }
    for fname, sql in outputs.items():
        path = d / fname
        con.execute(f"COPY ({sql}) TO '{esc(path)}' (FORMAT parquet)")
        print(f"Wrote {path}")

    # --- previews --------------------------------------------------------
    min_total = float(args.min_total)

    print(f"\n== Concentration by party, all accepted rows (parties with >= GBP {min_total:,.0f})")
    con.sql(
        f"""
        SELECT n.party_name, round(c.total_gbp / 1e6, 1) AS total_m, c.donors,
               round(100 * c.top1_share, 1) AS top1_pct,
               round(100 * c.top5_share, 1) AS top5_pct,
               round(100 * c.top10_share, 1) AS top10_pct,
               round(c.effective_donors, 1) AS effective_donors
        FROM conc_party_all c LEFT JOIN party_names n USING (party_id)
        WHERE c.total_gbp >= {min_total}
        ORDER BY c.total_gbp DESC
        """
    ).show(max_rows=40, max_width=200)

    print("\n== Sensitivity: what counts as a donor (top-1 and top-10 share, %)")
    con.sql(
        f"""
        SELECT n.party_name,
               round(100 * a.top1_share, 1)  AS top1_all,
               round(100 * c.top1_share, 1)  AS top1_excl_assoc,
               round(100 * a.top10_share, 1) AS top10_all,
               round(100 * b.top10_share, 1) AS top10_excl_agg,
               round(100 * c.top10_share, 1) AS top10_excl_assoc,
               round(100 * (1 - coalesce(b.total_gbp, 0) / a.total_gbp), 1) AS pct_value_aggregated,
               round(100 * (1 - coalesce(c.total_gbp, 0) / a.total_gbp), 1) AS pct_value_assoc
        FROM conc_party_all a
        LEFT JOIN conc_party_excl_aggregated b USING (party_id)
        LEFT JOIN conc_party_excl_associations c USING (party_id)
        LEFT JOIN party_names n USING (party_id)
        WHERE a.total_gbp >= {min_total}
        ORDER BY a.total_gbp DESC
        """
    ).show(max_rows=40, max_width=220)

    print("\n== Funding mix by party (% of donations)")
    con.sql(
        f"""
        SELECT n.party_name, round(m.total_gbp / 1e6, 1) AS total_m,
               round(100 * m.central_share, 0)      AS central,
               round(100 * m.in_kind_share, 0)      AS in_kind,
               round(100 * m.aggregated_share, 0)   AS aggregated,
               round(100 * m.individual_share, 0)   AS individuals,
               round(100 * m.company_share, 0)      AS companies,
               round(100 * m.trade_union_share, 0)  AS unions,
               round(100 * m.unincorporated_share, 0) AS unincorp,
               round(100 * m.other_share, 0)        AS other
        FROM mix m LEFT JOIN party_names n USING (party_id)
        WHERE m.total_gbp >= {min_total}
        ORDER BY m.total_gbp DESC
        """
    ).show(max_rows=40, max_width=200)

    n_year = con.execute("SELECT count(*) FROM conc_year_all").fetchone()[0]
    print(f"\nParty-year table: {n_year} rows (see the parquet; filter on donors before charting).")
    con.close()


if __name__ == "__main__":
    main()
