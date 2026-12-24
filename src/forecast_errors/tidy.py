"""Tidy tables for the forecast-errors project, shared by the notebook and the page.

All joins are on settlement date + settlement period (GB local clock), which
avoids the mixed UTC / local timestamps in the source files.

Sign convention: error = forecast - outturn (positive = forecast too high).

Which forecast goes with which meters (corrected 24 Dec 2026):
* WINDFOR and FUELHH both cover wind farms with operational metering, so they can be
  compared (https://bmrs.elexon.co.uk/wind-generation). The page uses this pair.
* NESO's incentive forecast (the `wind` view) is judged against settlement metering
  (B1610), not FUELHH. Comparing it with FUELHH mixes two sets of wind farms and made
  forecasts look far too low before 2024. It is used here only for wind capacity.
"""
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[2]
D = ROOT / "data" / "interim" / "forecast_errors"
GC = ROOT / "data" / "interim" / "grid_constraints"

WIND_SQL = f"""
WITH w AS (
    SELECT CAST("Date" AS DATE) AS sdate, "Settlement_period" AS sp,
           CAST("Datetime_GMT" AS TIMESTAMP) AS start_utc,
           "Capacity" AS capacity_raw, "Incentive_forecast" AS forecast,
           CAST("Forecast_Timestamp" AS TIMESTAMP) AS forecast_ts
    FROM '{D}/neso_da_wind.parquet'
    -- a few target periods appear twice (2026 re-uploads): keep the earliest forecast
    QUALIFY row_number() OVER (PARTITION BY "Date", "Settlement_period"
                               ORDER BY "Forecast_Timestamp") = 1
), w2 AS (
    SELECT *, median(capacity_raw) OVER (ORDER BY start_utc
               ROWS BETWEEN 96 PRECEDING AND 96 FOLLOWING) AS cap_med
    FROM w
)
SELECT w2.sdate, w2.sp, w2.start_utc, w2.forecast, w2.forecast_ts,
       -- two days carry a broken capacity value: fall back to the rolling median
       CASE WHEN abs(capacity_raw - cap_med) > 0.2 * cap_med THEN cap_med
            ELSE capacity_raw END AS capacity,
       abs(capacity_raw - cap_med) > 0.2 * cap_med AS capacity_fixed,
       f.generation AS outturn,
       w2.forecast - f.generation AS err,
       abs(w2.forecast - f.generation) AS abs_err,
       date_diff('minute', w2.forecast_ts, w2.start_utc) / 60.0 AS lead_hours
FROM w2
JOIN '{D}/fuelhh_wind.parquet' f
  ON f.settlementDate = w2.sdate AND f.settlementPeriod = w2.sp
"""

DEMAND_SQL = f"""
SELECT CAST("Date" AS DATE) AS sdate, "Settlement_Period" AS sp,
       "Demand_Forecast" AS forecast, "Demand_Outturn" AS outturn,
       "TRIAD_Avoidance_Corrected_Demand_Outturn" AS outturn_triad,
       -- as NESO measures it: against outturn with TRIAD avoidance added back
       "Demand_Forecast" - "TRIAD_Avoidance_Corrected_Demand_Outturn" AS err,
       abs("Demand_Forecast" - "TRIAD_Avoidance_Corrected_Demand_Outturn") AS abs_err,
       "APE" AS ape_neso, "Absolute_Error" AS abs_err_neso,
       CAST("Publish_Datetime" AS TIMESTAMP) AS forecast_ts
FROM '{D}/neso_da_demand_hh.parquet'
"""

CONSTRAINTS_SQL = f"""
SELECT CAST("Date" AS DATE) AS sdate,
       "Thermal constraints cost" AS thermal_cost,
       "Thermal constraints volume" AS thermal_volume,
       "Reducing largest loss cost" + "Increasing system inertia cost"
         + "Voltage constraints cost" + "Thermal constraints cost" AS total_cost
FROM '{GC}/neso_constraint_breakdown.parquet'
"""


METERED_SQL = f"""
-- Metered wind by half-hour, with gaps in the metering flagged. Some half-hours read zero, or
-- drop by more than 5 GW to under 40% of the level 90 minutes either side and come straight
-- back. The whole fleet doesn't stop like that, so these are missing data, not output.
WITH m AS (
    SELECT DISTINCT CAST(startTime AS TIMESTAMP) AS t, settlementDate AS sdate, settlementPeriod AS sp, generation AS mw
    FROM '{D}/fuelhh_wind.parquet'
)
SELECT m.*, m.mw = 0 OR coalesce(m.mw < 0.4 * (a.mw + b.mw) / 2 AND (a.mw + b.mw) / 2 - m.mw > 5000, FALSE) AS gap
FROM m LEFT JOIN m a ON a.t = m.t - INTERVAL 90 MINUTE LEFT JOIN m b ON b.t = m.t + INTERVAL 90 MINUTE
"""

# Wind constrained off by calendar year, MWh, wind farms only: paid to and paid by wind farms.
# Source: Renewable Energy Foundation (www.ref.org.uk), read 24 Dec 2026. 2026 is to 30 November.
REF_WIND = {2018: 1724188, 2019: 1940178, 2020: 3695995 + 24, 2021: 2269671 + 79338, 2022: 3879008 + 19611,
            2023: 4363692 + 989, 2024: 8332974 + 29852, 2025: 10155396 + 85941, 2026: 10336049 + 1460623}

WINDFOR_SQL = f"""
-- WINDFOR is hourly. Day-ahead = the latest morning (07:00-11:59 UTC) publication
-- on the UTC day before the target hour.
WITH x AS (
    SELECT CAST(startTime AS TIMESTAMP) AS start_utc,
           CAST(publishTime AS TIMESTAMP) AS publish_utc,
           generation AS forecast
    FROM '{D}/windfor_morning.parquet'
    WHERE CAST(startTime AS DATE) = CAST(publishTime AS DATE) + 1
    QUALIFY row_number() OVER (PARTITION BY startTime ORDER BY publishTime DESC) = 1
)
SELECT x.start_utc, x.publish_utc, x.forecast, f.sdate, f.sp, f.outturn,
       x.forecast - f.outturn AS err, abs(x.forecast - f.outturn) AS abs_err
FROM x JOIN (
    -- metered wind averaged over the hour, both half-hours needed and neither a gap
    SELECT date_trunc('hour', t) AS start_utc, avg(mw) AS outturn, min(sdate) AS sdate, arg_min(sp, t) AS sp
    FROM metered WHERE NOT gap GROUP BY 1 HAVING count(*) = 2
) f USING (start_utc)
"""


def _con():
    con = duckdb.connect()
    con.sql(f"CREATE OR REPLACE VIEW wind AS {WIND_SQL}")
    con.sql(f"CREATE OR REPLACE VIEW demand AS {DEMAND_SQL}")
    con.sql(f"CREATE OR REPLACE VIEW constraints AS {CONSTRAINTS_SQL}")
    con.sql(f"CREATE OR REPLACE VIEW metered AS {METERED_SQL}")
    con.sql(f"CREATE OR REPLACE VIEW windfor AS {WINDFOR_SQL}")
    return con


def _query(sql):
    """Run SQL against the views and return a DataFrame, keeping the connection
    open until the result is materialised (a relation does not keep it alive)."""
    con = _con()
    try:
        return con.sql(sql).df()
    finally:
        con.close()


def add_calendar(df):
    """Year, GB financial year (Apr-Mar), winter flag and peak flag (17:00-19:00 local)."""
    import pandas as pd
    d = pd.to_datetime(df["sdate"])
    df["year"] = d.dt.year
    df["fy"] = (d.dt.year - (d.dt.month < 4)).astype(str) + "-" + \
               (d.dt.year - (d.dt.month < 4) + 1).astype(str).str[-2:]
    df["winter"] = d.dt.month.isin([12, 1, 2])
    df["peak"] = df["sp"].between(35, 38)
    return df


def wind_hh():
    return add_calendar(_query("SELECT * FROM wind ORDER BY sdate, sp"))


def demand_hh():
    return add_calendar(_query("SELECT * FROM demand ORDER BY sdate, sp"))


def windfor_hh():
    """Hourly day-ahead WINDFOR forecast against metered wind (FUELHH), with NESO's wind
    capacity. Rows are hours; sp is the first half-hour of each."""
    sql = """
    SELECT f.*, w.capacity, w.forecast AS neso_forecast, w.forecast_ts AS neso_ts,
           w.forecast_ts > w.start_utc AS neso_ts_late
    FROM windfor f LEFT JOIN wind w USING (sdate, sp)
    ORDER BY f.start_utc
    """
    df = add_calendar(_query(sql))
    df["capacity"] = df["capacity"].ffill().bfill()
    return df


def curtailment_check(start, end):
    """NESO's daily thermal volume against accepted bids on wind units (Elexon), MWh.

    Needs the day files from src.b6_winter.fetch for the same dates. Adds wind_bids_mwh
    to daily(): what wind units were actually turned down, all reasons.
    """
    import pandas as pd
    from src.b6_winter import tidy as b6   # only this check needs the winter data
    up = b6.unit_periods(start, end)
    bids = up[up["fuel"].eq("Wind")].groupby("settlementDate")["down_mwh"].sum()
    df = daily()
    df["sdate"] = pd.to_datetime(df["sdate"])
    df = df[df["sdate"].between(start, end)].dropna(subset=["thermal_volume"])
    return df.assign(wind_bids_mwh=df["sdate"].map(bids).fillna(0))


def net_hh():
    """Hours with both a wind and a demand forecast (Apr 2021 on), demand averaged over the hour.

    shortfall = (demand outturn - demand forecast) + (wind forecast - wind outturn):
    positive means the system ended up shorter than the day-ahead picture.
    """
    sql = """
    SELECT f.sdate, f.sp, f.outturn AS wind_outturn, f.err AS wind_err,
           (a.err + b.err) / 2.0 AS demand_err, f.err - (a.err + b.err) / 2.0 AS shortfall
    FROM windfor f JOIN demand a ON a.sdate = f.sdate AND a.sp = f.sp
                   JOIN demand b ON b.sdate = f.sdate AND b.sp = f.sp + 1
    ORDER BY f.start_utc
    """
    return add_calendar(_query(sql))


def metered_gaps():
    """Half-hours where metered wind is missing rather than low (see METERED_SQL)."""
    return _query("SELECT * FROM metered WHERE gap ORDER BY t")


def wind_only_ratio():
    """Share of NESO's yearly thermal volume that was wind, from REF's yearly totals."""
    v = _query("SELECT year(sdate) AS year, -sum(thermal_volume) AS mwh FROM constraints "
               "WHERE sdate <= DATE '2026-11-30' GROUP BY 1").set_index("year")["mwh"]
    return {y: mwh / v[y] for y, mwh in REF_WIND.items()}


def winter_hourly(start="2025-11-01", end="2026-03-31"):
    """Hourly WINDFOR, metered wind and accepted bids on wind units (no daily averaging), MW."""
    import pandas as pd
    from src.b6_winter import tidy as b6
    up = b6.unit_periods(start, end)
    off = up[up["fuel"].eq("Wind")].groupby(pd.to_datetime(up["startTime"]).dt.floor("h"))["down_mwh"].sum()
    f = windfor_hh()
    f = f[pd.to_datetime(f["sdate"]).between(start, end)].copy()
    f["off"] = pd.to_datetime(f["start_utc"]).map(off).fillna(0)
    return f


def daily():
    """Daily wind energy forecast vs outturn (MWh), with constraint volume and costs.

    thermal_volume is negative when generation was turned down; most of that is
    Scottish wind, so outturn_adj = outturn + |thermal_volume| is an estimate of what
    wind could have generated without curtailment. It is NOT an upper bound: over a
    winter it exceeds the accepted bids of wind units, because it includes other fuels,
    but on some days it is lower (see curtailment_check).
    """
    sql = f"""
    WITH d AS (
        SELECT f.sdate, count(*) AS hours, sum(f.forecast) AS forecast_mwh, sum(f.outturn) AS outturn_mwh,
               avg(f.abs_err) AS wind_mae, avg(w.capacity) AS capacity
        FROM windfor f LEFT JOIN wind w USING (sdate, sp) GROUP BY 1
    ), full_days AS (   -- constraint volumes are daily, so keep only days with every hour
        SELECT CAST(settlementDate AS DATE) AS sdate, count(*) / 2 AS hours_in_day
        FROM '{D}/fuelhh_wind.parquet' GROUP BY 1
    )
    SELECT d.*, c.thermal_volume, c.thermal_cost, c.total_cost
    FROM d JOIN full_days k ON k.sdate = d.sdate AND k.hours_in_day = d.hours
           LEFT JOIN constraints c ON c.sdate = d.sdate
    ORDER BY d.sdate
    """
    df = _query(sql)
    df["curtailed_mwh"] = (-df["thermal_volume"]).clip(lower=0)
    df["outturn_adj_mwh"] = df["outturn_mwh"] + df["curtailed_mwh"]
    df["err_mwh"] = df["forecast_mwh"] - df["outturn_mwh"]
    df["err_adj_mwh"] = df["forecast_mwh"] - df["outturn_adj_mwh"]
    df["sp"] = 0
    return add_calendar(df).drop(columns=["sp", "peak"])
