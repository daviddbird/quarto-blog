"""Split the wind shortfall into wind that didn't blow and wind that was switched off.

    gap       = forecast - metered wind
    curtailed = accepted bids on wind units (all, and the SO-flagged part)
    weather   = gap - curtailed   (negative: more wind was available than forecast)

Two forecasts are used, both from data/interim/forecast_errors: NESO's incentive forecast
(half-hourly) and WINDFOR, the morning-before publication on BMRS (hourly).

Price test, hourly: spread = imbalance price - APX market index price. The market index is
mostly short-term trading, NOT the day-ahead auction, so correlations here are not
directly comparable with ones that use a day-ahead price.

Run from the repo root, after fetch.py:
    python -m src.wind_shortfall.split
"""
import argparse

import duckdb
import pandas as pd

from src.b6_winter import tidy as W
from src.forecast_errors import tidy as F

OUT = W.ROOT / "data" / "interim" / "wind_shortfall"
KEY = ["settlementDate", "settlementPeriod"]


def halfhours(start, end):
    """One row per half-hour: metered wind, forecast and curtailed wind, all in MW."""
    w = F.wind_hh().rename(columns={"sdate": "settlementDate", "sp": "settlementPeriod",
                                    "forecast": "neso_mw", "outturn": "metered_mw"})
    w["settlementDate"] = pd.to_datetime(w["settlementDate"])
    w = w[w["settlementDate"].between(start, end)][KEY + ["start_utc", "neso_mw", "metered_mw"]]
    up = W.unit_periods(start, end)
    wind = up[(up["fuel"] == "Wind") & (up["down_mwh"] > 0)].copy()
    wind["so_mwh"] = wind["down_mwh"].where(wind["so"], 0)
    wind["north_mwh"] = wind["down_mwh"].where(wind["region"] == "North of B6", 0)
    c = wind.groupby(KEY)[["down_mwh", "so_mwh", "north_mwh"]].sum() * 2   # MWh per half-hour to MW
    c.columns = ["curtailed_mw", "curtailed_so_mw", "curtailed_north_mw"]
    out = w.merge(c.reset_index(), on=KEY, how="left").fillna({k: 0 for k in c.columns})
    return out.sort_values(KEY).reset_index(drop=True)


def hourly(hh):
    """Hourly means, with WINDFOR joined on the hour."""
    h = hh.assign(hour=pd.to_datetime(hh["start_utc"]).dt.floor("h"))
    cols = [c for c in h.columns if c.endswith("_mw") or c in ("ssp", "niv", "apx")]
    h = h.groupby("hour")[cols].mean().reset_index()
    wf = F.windfor_hh()[["start_utc", "forecast"]].rename(columns={"start_utc": "hour", "forecast": "windfor_mw"})
    wf["hour"] = pd.to_datetime(wf["hour"])
    return h.merge(wf, on="hour", how="left")


def add_prices(hh, start, end):
    files = [OUT / f"system_prices_{d:%Y-%m-%d}.parquet" for d in pd.date_range(start, end)]
    if not all(f.exists() for f in files):
        print("System prices missing: run python -m src.wind_shortfall.fetch first\n")
        return hh
    listed = ", ".join(f"'{f}'" for f in files)
    p = duckdb.sql(f"""SELECT DISTINCT settlementDate::DATE AS settlementDate, settlementPeriod,
                              systemSellPrice AS ssp, netImbalanceVolume AS niv
                       FROM read_parquet([{listed}], union_by_name=true)""").df()
    p["settlementDate"] = pd.to_datetime(p["settlementDate"])
    m = W.halfhourly_context(start, end)[KEY + ["apx_price"]].rename(columns={"apx_price": "apx"})
    return hh.merge(p, on=KEY, how="left").merge(m, on=KEY, how="left")


def winter(start="2025-11-01", end="2026-03-31"):
    """Hourly WINDFOR, metered wind and switched-off wind over a whole winter, MW."""
    f = F.windfor_hh()[["start_utc", "forecast"]]
    f["hour"] = pd.to_datetime(f["start_utc"])
    m = duckdb.sql(f"""SELECT date_trunc('hour', startTime::TIMESTAMP) AS hour, avg(generation) AS metered
                       FROM '{F.D}/fuelhh_wind.parquet'
                       WHERE settlementDate BETWEEN '{start}' AND '{end}' GROUP BY 1 HAVING count(*) = 2""").df()
    up = W.unit_periods(start, end)
    c = up[(up["fuel"] == "Wind") & (up["down_mwh"] > 0)]
    off = c.groupby(pd.to_datetime(c["startTime"]).dt.floor("h"))["down_mwh"].sum()   # MWh in the hour = mean MW
    out = m.merge(f[["hour", "forecast"]], on="hour").sort_values("hour").reset_index(drop=True)
    out["off"] = out["hour"].map(off).fillna(0)
    out["available"] = out["metered"] + out["off"]
    return out


def second_pair(start, end):
    """NESO's incentive forecast with settlement metering, half-hourly, MW.

    The independent check on WINDFOR with FUELHH: see settlement.py for why each forecast
    belongs with its own meters. Needs settlement_wind.parquet.
    """
    f = F.wind_hh().rename(columns={"sdate": "settlementDate", "sp": "settlementPeriod"})
    f["settlementDate"] = pd.to_datetime(f["settlementDate"])
    m = duckdb.sql(f"SELECT settlementDate, settlementPeriod, sum(mwh) * 2 AS metered "
                   f"FROM '{OUT}/settlement_wind.parquet' GROUP BY ALL").df()
    m["settlementDate"] = pd.to_datetime(m["settlementDate"])
    up = W.unit_periods(start, end)
    off = up[(up["fuel"] == "Wind") & (up["down_mwh"] > 0)].groupby(KEY)["down_mwh"].sum().mul(2).rename("off").reset_index()
    out = f.loc[f["settlementDate"].between(start, end), KEY + ["forecast"]].merge(m, on=KEY).merge(off, on=KEY, how="left")
    out["off"] = out["off"].fillna(0)
    out["available"] = out["metered"] + out["off"]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2026-11-24")
    ap.add_argument("--end", default="2026-11-27")
    a = ap.parse_args()
    pd.set_option("display.width", 200, "display.max_columns", 30)

    hh = add_prices(halfhours(a.start, a.end), a.start, a.end)
    h = hourly(hh)
    print(f"{len(hh)} half-hours, {len(h)} hours, WINDFOR missing in {h['windfor_mw'].isna().sum()}\n")

    h["day"] = h["hour"].dt.date
    print("GWh per day")
    d = h.groupby("day")[["neso_mw", "windfor_mw", "metered_mw", "curtailed_mw",
                          "curtailed_so_mw", "curtailed_north_mw"]].sum() / 1000
    d.columns = [c.replace("_mw", "") for c in d.columns]
    d.loc["Total"] = d.sum()
    for f in ("neso", "windfor"):
        d[f"gap_{f}"] = d[f] - d["metered"]
        d[f"weather_{f}"] = d[f"gap_{f}"] - d["curtailed"]
    print(d.round(1).to_string(), "\n")

    if "ssp" in h:
        h["spread"] = h["ssp"] - h["apx"]
        print(f"Hourly correlation with the spread (imbalance - APX market index), n = {len(h)}")
        for f in ("neso", "windfor"):
            dev = h["metered_mw"] - h[f"{f}_mw"]
            print(f"  {f:8} metered - forecast: {dev.corr(h['spread']):+.2f}   "
                  f"with curtailment added back: {(dev + h['curtailed_mw']).corr(h['spread']):+.2f}")
        print(f"  curtailed wind alone: {h['curtailed_mw'].corr(h['spread']):+.2f}")
        print(f"\nHighest imbalance price: £{hh['ssp'].max():.2f}/MWh (half-hourly)")

    OUT.mkdir(parents=True, exist_ok=True)
    duckdb.sql(f"COPY (SELECT * FROM h) TO '{OUT / 'split_hourly.parquet'}' (FORMAT parquet)")


if __name__ == "__main__":
    main()
