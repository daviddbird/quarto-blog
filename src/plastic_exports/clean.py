"""Build a tidy monthly table of UK plastic waste exports (CN 3915).

Reads the Parquet written by fetch.py and writes
    data/interim/plastic_exports/exports_monthly.parquet

One row per month x destination country x CN8 code, exports only
(HMRC flow types 2 = EU exports, 4 = non-EU exports), with:
    tonnes, value_gbp, country name, ISO code, HMRC region (Area1a),
    is_eu (EU27) and is_oecd (current OECD membership, 38 countries).

Membership lists are static (today's membership applied to every year),
which is how the BAN trade summaries describe non-OECD destinations.

Run from the repo root:
    python -m src.plastic_exports.clean
"""
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[2]
D = ROOT / "data" / "interim" / "plastic_exports"

EU27 = [
    "AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE",
    "IT", "LV", "LT", "LU", "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE",
]
OECD = [
    "AU", "AT", "BE", "CA", "CL", "CO", "CR", "CZ", "DK", "EE", "FI", "FR", "DE", "GR",
    "HU", "IS", "IE", "IL", "IT", "JP", "KR", "LV", "LT", "LU", "MX", "NL", "NZ", "NO",
    "PL", "PT", "SK", "SI", "ES", "SE", "CH", "TR", "US", "GB",
]


def sql_list(codes):
    return "(" + ", ".join(f"'{c}'" for c in codes) + ")"


def main():
    con = duckdb.connect()
    out = D / "exports_monthly.parquet"
    con.sql(f"""
        COPY (
            SELECT
                o.MonthId                                   AS month_id,
                make_date(o.MonthId // 100, o.MonthId % 100, 1) AS month,
                o.FlowTypeId                                AS flow_type_id,
                o.CommodityId                               AS cn8,
                c.CountryCodeAlpha                          AS iso2,
                CASE c.CountryCodeAlpha
                     WHEN 'TR' THEN 'Türkiye'
                     WHEN 'US' THEN 'United States'  -- HMRC has two US ids
                     ELSE c.CountryName END                 AS country,
                c.Area1a                                    AS hmrc_region,
                c.CountryCodeAlpha IN {sql_list(EU27)}      AS is_eu,
                c.CountryCodeAlpha IN {sql_list(OECD)}      AS is_oecd,
                sum(o.NetMass) / 1000.0                     AS tonnes,
                sum(o.Value)                                AS value_gbp
            FROM '{D / "ots_3915.parquet"}' o
            LEFT JOIN '{D / "country.parquet"}' c USING (CountryId)
            WHERE o.FlowTypeId IN (2, 4)
            GROUP BY ALL
            ORDER BY month_id, tonnes DESC
        ) TO '{out}' (FORMAT parquet)
    """)

    print(f"wrote {out.relative_to(ROOT)}")
    print(con.sql(f"""
        SELECT count(*) AS rows,
               min(month_id) AS first_month, max(month_id) AS last_month,
               count(DISTINCT iso2) AS countries,
               round(sum(tonnes)) AS tonnes,
               count(*) FILTER (WHERE iso2 IS NULL) AS unmatched_country
        FROM '{out}'
    """))


if __name__ == "__main__":
    main()
