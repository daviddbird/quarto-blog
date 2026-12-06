#!/usr/bin/env python3
"""
Phase 2: type and flag the raw Electoral Commission donations.

Reads   data/interim/party_funding/raw_donations.parquet   (all text)
Writes  data/interim/party_funding/donations_clean.parquet

No rows are dropped. Rows get flags instead, so that each analysis states its
own filter explicitly. Key columns added:

  value_gbp          DECIMAL(14,2), parsed from '£1,234.56'
  donation_date      accepted_date, else received_date, else reported_date
  date_source        which of those three was used
  stream             donation | public_funds | unreported_total
                     | impermissible_or_unidentified
  is_accepted_donation
                     stream = 'donation' AND no returned/forfeited/deferred action
  reg_no_clean       company registration number: whitespace and '?' removed,
                     purely numeric values zero-padded to 8 characters
  reg_no_format      missing | numeric | prefixed (e.g. SC123456) | other
  reg_no_padded      True if leading zeros had to be restored
  reg_no_uncertain   True if the raw value contained '?'

Run from the repo root:
  python src/party_funding/clean.py

Requires: duckdb
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import duckdb

MACROS = """
CREATE OR REPLACE TEMP MACRO ec_bool(x) AS
    CASE x WHEN 'True' THEN TRUE WHEN 'False' THEN FALSE END;
CREATE OR REPLACE TEMP MACRO ec_date(x) AS
    CAST(try_strptime(x, '%d/%m/%Y') AS DATE);
"""

CLEAN_SQL = """
CREATE OR REPLACE TABLE clean AS
WITH typed AS (
    SELECT
        ECRef                                         AS ec_ref,
        TRY_CAST(RegulatedEntityId AS BIGINT)         AS regulated_entity_id,
        RegulatedEntityName                           AS regulated_entity_name,
        RegulatedEntityType                           AS regulated_entity_type,
        RegulatedDoneeType                            AS regulated_donee_type,
        TRY_CAST(AccountingUnitId AS BIGINT)          AS accounting_unit_id,
        AccountingUnitName                            AS accounting_unit_name,
        ec_bool(AccountingUnitsAsCentralParty)        AS accounting_units_as_central_party,
        RegisterName                                  AS register_name,
        TRY_CAST(DonorId AS BIGINT)                   AS donor_id,
        DonorName                                     AS donor_name,
        DonorStatus                                   AS donor_status,
        Postcode                                      AS postcode,
        CompanyRegistrationNumber                     AS company_registration_number_raw,
        Value                                         AS value_raw,
        TRY_CAST(replace(replace(Value, '£', ''), ',', '') AS DECIMAL(14,2)) AS value_gbp,
        ec_date(AcceptedDate)                         AS accepted_date,
        ec_date(ReceivedDate)                         AS received_date,
        ec_date(ReportedDate)                         AS reported_date,
        DonationType                                  AS donation_type,
        NatureOfDonation                              AS nature_of_donation,
        DonationAction                                AS donation_action,
        PurposeOfVisit                                AS purpose_of_visit,
        CampaigningName                               AS campaigning_name,
        ReportingPeriodName                           AS reporting_period_name,
        ec_bool(IsSponsorship)                        AS is_sponsorship,
        ec_bool(IsBequest)                            AS is_bequest,
        ec_bool(IsAggregation)                        AS is_aggregation,
        ec_bool(IsIrishSource)                        AS is_irish_source,
        ec_bool(IsReportedPrePoll)                    AS is_reported_pre_poll,
        snapshot_date
    FROM read_parquet('__SRC__')
),
reg AS (
    SELECT *,
        nullif(regexp_replace(upper(company_registration_number_raw), '[\\s?]', '', 'g'), '')
            AS reg_stripped
    FROM typed
),
derived AS (
    SELECT * EXCLUDE (reg_stripped),
        CASE
            WHEN reg_stripped IS NULL THEN NULL
            WHEN regexp_matches(reg_stripped, '^[0-9]{1,8}$') THEN lpad(reg_stripped, 8, '0')
            ELSE reg_stripped
        END AS reg_no_clean,
        CASE
            WHEN reg_stripped IS NULL THEN 'missing'
            WHEN regexp_matches(reg_stripped, '^[0-9]{1,8}$') THEN 'numeric'
            WHEN regexp_matches(reg_stripped, '^[A-Z]{2}[0-9]{6}$') THEN 'prefixed'
            ELSE 'other'
        END AS reg_no_format,
        coalesce(reg_stripped IS NOT NULL
                 AND regexp_matches(reg_stripped, '^[0-9]{1,7}$'), FALSE) AS reg_no_padded,
        coalesce(company_registration_number_raw LIKE '%?%', FALSE)       AS reg_no_uncertain,
        coalesce(accepted_date, received_date, reported_date)             AS donation_date,
        CASE
            WHEN accepted_date IS NOT NULL THEN 'accepted'
            WHEN received_date IS NOT NULL THEN 'received'
            WHEN reported_date IS NOT NULL THEN 'reported'
        END AS date_source,
        CASE
            WHEN donation_type = 'Public Funds' OR donor_status = 'Public Fund'
                THEN 'public_funds'
            WHEN donation_type = 'Total value of donations not reported individually'
                THEN 'unreported_total'
            WHEN donation_type IN ('Impermissible Donor', 'Unidentified Donor')
                 OR donor_status IN ('Impermissible Donor', 'Unidentifiable Donor')
                THEN 'impermissible_or_unidentified'
            ELSE 'donation'
        END AS stream
    FROM reg
)
SELECT *,
    year(donation_date) AS donation_year,
    (stream = 'donation' AND donation_action IS NULL) AS is_accepted_donation,
    (donation_type IN ('Non Cash', 'Visit')) AS is_in_kind
FROM derived
"""

# (raw column, clean column): non-null counts must match, i.e. nothing failed to parse
PARSE_CHECKS = [
    ("Value", "value_gbp"),
    ("AcceptedDate", "accepted_date"),
    ("ReceivedDate", "received_date"),
    ("ReportedDate", "reported_date"),
    ("RegulatedEntityId", "regulated_entity_id"),
    ("DonorId", "donor_id"),
    ("AccountingUnitId", "accounting_unit_id"),
]

SUMMARIES = [
    (
        "Stream x action (is no_action = accepted?)",
        """
        SELECT stream, donation_action IS NULL AS no_action,
               count(*) AS rows, sum(value_gbp) AS total_gbp
        FROM clean GROUP BY ALL ORDER BY stream, no_action DESC
        """,
    ),
    (
        "Which date was used",
        "SELECT date_source, count(*) AS rows FROM clean GROUP BY 1 ORDER BY rows DESC",
    ),
    (
        "Registration numbers for Company / LLP donors",
        """
        SELECT donor_status, reg_no_format, reg_no_padded, count(*) AS rows
        FROM clean
        WHERE donor_status IN ('Company', 'Limited Liability Partnership')
        GROUP BY ALL ORDER BY donor_status, rows DESC
        """,
    ),
    (
        "Aggregation flag, accepted party donations",
        """
        SELECT is_aggregation, count(*) AS rows,
               sum(value_gbp) AS total_gbp, median(value_gbp) AS median_gbp
        FROM clean
        WHERE is_accepted_donation AND regulated_entity_type = 'Political Party'
        GROUP BY 1 ORDER BY 1
        """,
    ),
    (
        "Accounting units: central-party flag vs unit names (party rows)",
        """
        SELECT accounting_units_as_central_party AS flag, accounting_unit_name,
               count(*) AS rows
        FROM clean WHERE regulated_entity_type = 'Political Party'
        GROUP BY ALL ORDER BY rows DESC LIMIT 12
        """,
    ),
    (
        "Ten largest values",
        """
        SELECT value_gbp, stream, donation_type, nature_of_donation,
               regulated_entity_name, donor_name
        FROM clean ORDER BY value_gbp DESC LIMIT 10
        """,
    ),
    (
        "Donor names with several DonorIds (accepted donations)",
        """
        SELECT donor_name, count(DISTINCT donor_id) AS donor_ids,
               count(DISTINCT regulated_entity_id) AS recipients, count(*) AS rows
        FROM clean WHERE is_accepted_donation
        GROUP BY 1 HAVING count(DISTINCT donor_id) > 1
        ORDER BY rows DESC LIMIT 10
        """,
    ),
]


def esc(path: Path) -> str:
    return str(path).replace("'", "''")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dir", default="data/interim/party_funding")
    args = p.parse_args()

    src = Path(args.dir) / "raw_donations.parquet"
    dst = Path(args.dir) / "donations_clean.parquet"
    if not src.exists():
        sys.exit(f"{src} not found: run load.py first")

    con = duckdb.connect()
    con.execute(MACROS)
    con.execute(CLEAN_SQL.replace("__SRC__", esc(src)))

    # --- integrity checks -------------------------------------------------
    n_raw = con.execute(f"SELECT count(*) FROM read_parquet('{esc(src)}')").fetchone()[0]
    n_clean, n_ecref = con.execute("SELECT count(*), count(DISTINCT ec_ref) FROM clean").fetchone()
    assert n_raw == n_clean, f"row count changed: {n_raw} -> {n_clean}"
    assert n_clean == n_ecref, "ECRef is not unique"

    problems = []
    for raw_col, clean_col in PARSE_CHECKS:
        raw_n = con.execute(f"SELECT count({raw_col}) FROM read_parquet('{esc(src)}')").fetchone()[0]
        clean_n = con.execute(f"SELECT count({clean_col}) FROM clean").fetchone()[0]
        if raw_n != clean_n:
            problems.append(f"{raw_col}: {raw_n - clean_n} values failed to parse")
    if problems:
        sys.exit("Parse failures:\n  " + "\n  ".join(problems))
    print(f"OK: {n_clean} rows, unique ECRef, all typed columns parsed without loss")

    con.execute(f"COPY (SELECT * FROM clean) TO '{esc(dst)}' (FORMAT parquet)")
    print(f"Wrote {dst}")

    # --- summaries to eyeball ---------------------------------------------
    for title, sql in SUMMARIES:
        print(f"\n== {title}")
        con.sql(sql).show(max_width=200)
    con.close()


if __name__ == "__main__":
    main()
