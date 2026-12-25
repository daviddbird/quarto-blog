"""Test the Reading wind series against recorded British wind output.

Two separate tests, because no single source does both well:
* Level: UK load factors by year, 2010-2019, onshore and offshore, from official statistics.
* Timing and still spells: metered output by hour, from 16 April 2018 to 31 December 2020. This
  reuses the forecast-errors project (Elexon FUELHH, with its rules for metering gaps) and NESO's
  wind capacity. Run `python -m src.forecast_errors.fetch` first if those files are missing.

Known limits
* The metered output and NESO's capacity cover slightly different sets of wind farms, so the
  recorded capacity factor here is good for timing and less reliable for level.
* Recorded output is after wind farms were switched off, had outages or lost output to wakes.
  The Reading series leaves all of that out.
* The metered figure mixes onshore and offshore. OFFSHORE_SHARE is an assumption: see share_test().
"""
from pathlib import Path

import duckdb
import pandas as pd

from src.forecast_errors import tidy as fe

ROOT = Path(__file__).resolve().parents[2]
WEATHER = ROOT / "data" / "interim" / "grid_2050" / "weather_uk.parquet"

OFFSHORE_SHARE = 0.65
WINTER = [10, 11, 12, 1, 2, 3]

# UK load factors, %, on mid-year capacity. BEIS (2020), Wind powered electricity in the UK, Energy Trends
# https://assets.publishing.service.gov.uk/media/5e7b4e6d86650c743d2f6cdc/Wind_powered_electricity_in_the_UK.pdf
OFFICIAL = pd.DataFrame({
    "onshore": [21.8, 27.9, 25.8, 28.4, 26.2, 29.3, 23.6, 28.0, 26.4, 26.5],
    "offshore": [30.5, 37.0, 35.8, 39.1, 37.3, 41.5, 36.0, 38.9, 40.1, 40.5]},
    index=pd.Index(range(2010, 2020), name="year")) / 100


def weather():
    return duckdb.sql(f"SELECT * FROM '{WEATHER.as_posix()}' ORDER BY time_utc").df().set_index("time_utc")


def levels():
    """Average capacity factor by year: the 2021 farms in the Reading series, and official figures."""
    w = weather()[["wind_onshore_2021", "wind_offshore_2021"]]
    y = w.groupby(w.index.year).mean().rename(columns=lambda c: c.split("_")[1])
    out = y.loc[OFFICIAL.index].join(OFFICIAL, lsuffix="_reading", rsuffix="_official")
    for k in ["onshore", "offshore"]:
        out[f"{k}_ratio"] = out[f"{k}_official"] / out[f"{k}_reading"]
    return out


def hourly(share=OFFSHORE_SHARE):
    """One row per hour, missing hours left blank: modelled and recorded capacity factor."""
    con = fe._con()
    rec = con.sql("""
        SELECT m.h, m.mw, c.capacity FROM
          (SELECT date_trunc('hour', t) AS h, avg(mw) AS mw FROM metered WHERE NOT gap
           GROUP BY 1 HAVING count(*) = 2) m
        JOIN (SELECT date_trunc('hour', start_utc) AS h, avg(capacity) AS capacity FROM wind GROUP BY 1) c USING (h)
        WHERE m.h < TIMESTAMP '2021-01-01' ORDER BY 1""").df().set_index("h")
    con.close()
    w = weather()
    mix = share * w["wind_offshore_2021"] + (1 - share) * w["wind_onshore_2021"]
    # the series gives wind on the hour; metering averages the hour that follows
    mix = (mix + mix.shift(-1)) / 2
    d = rec.assign(recorded=rec["mw"] / rec["capacity"], modelled=mix.reindex(rec.index)).dropna()
    return d.asfreq("h")


def share_test(shares=(0.55, 0.65, 0.75)):
    rows = {}
    for s in shares:
        d = hourly(s)
        rows[f"{s:.0%}"] = {"hourly correlation": d["modelled"].corr(d["recorded"]),
                            "modelled average": d["modelled"].mean(), "recorded average": d["recorded"].mean()}
    return pd.DataFrame(rows).T.rename_axis("offshore share")


def rolling(d, hours):
    """Average over each run of this many hours, labelled by its last hour; 5% may be missing."""
    return d[["modelled", "recorded"]].rolling(hours, min_periods=int(hours * 0.95)).mean().dropna()


def stillest(d, hours=168, n=10, months=WINTER, by="recorded", apart_days=10):
    """The n lowest spells, never two within apart_days of each other."""
    r = rolling(d, hours)
    r = r[r.index.month.isin(months)].sort_values(by)
    keep = []
    for t in r.index:
        if all(abs(t - k) >= pd.Timedelta(days=apart_days) for k in keep):
            keep.append(t)
        if len(keep) == n:
            break
    out = r.loc[keep]
    out.insert(0, "starts", [t - pd.Timedelta(hours=hours - 1) for t in keep])
    return out.reset_index(drop=True)


def runs_below(d, level):
    """Lengths in hours of every unbroken run below this capacity factor."""
    out = {}
    for c in ["modelled", "recorded"]:
        low = d[c] < level
        out[c] = low.groupby((low != low.shift()).cumsum()).sum()
    return out


def by_rank(d, steps=(1, 5, 10, 25, 50, 75, 90, 95, 99)):
    """Compare like-ranked hours: the stillest 1% of each series, the middle hour of each, and so on.

    Grouping hours by modelled output instead would exaggerate the gap at both ends, because hours the
    model gets wrong by chance collect there.
    """
    q = [x / 100 for x in steps]
    out = d[["modelled", "recorded"]].dropna().quantile(q)
    out.index = pd.Index([f"{x}%" for x in steps], name="share of hours stiller than this")
    return out.assign(ratio=out["recorded"] / out["modelled"])
