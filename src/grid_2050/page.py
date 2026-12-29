"""Work out every figure on the page, projects/grid-2050/index.qmd, and save them for it to read.

Run from the repo root, after the steps in README.md (about five minutes):
    python -m src.grid_2050.page

Outputs, in data/interim/grid_2050/
    page_numbers.json     single figures and small tables
    page_years.parquet    hours short in each year, Grid Sim, 1985-2020
    page_cold.parquet     extra demand by temperature: both studies and the trial
    page_week.parquet     16 to 24 December 2010, hour by hour
The notebooks explain the method. This only gathers the results.
"""
import json
from itertools import combinations
from math import factorial

import numpy as np
import pandas as pd

from src.grid_2050 import europe, gridsim
from src.grid_2050 import heating as ht
from src.grid_2050 import more_years as my
from src.grid_2050 import staircase as st
from src.grid_2050 import within_day as wd
from src.grid_2050.fetch import OUT, save
from src.grid_2050.model import hours_short, run

WEEK = ("2010-12-16", "2010-12-24")


def plain(x):
    """Numbers JSON can hold."""
    if isinstance(x, dict):
        return {str(k): plain(v) for k, v in x.items()}
    if isinstance(x, pd.DataFrame):
        return plain(x.to_dict("index"))
    if isinstance(x, pd.Series):
        return plain(x.to_dict())
    if isinstance(x, (np.bool_, np.integer, np.floating)):
        return x.item()
    return str(x) if isinstance(x, pd.Timestamp) else x


def many_years(w, pub, data, gs):
    def version(years=my.YEARS, wind="regions", draws=2, **k):
        return my.compare(my.Estimate(years, w, pub, wind=wind), data, gs, draws=draws, **k)
    main = version(draws=5)
    versions = {"main": main, "heating": version(heating=True), "uk wind": version(wind="uk"), "all estimated": version(published_too=False),
                **{f"without {y}": version([k for k in my.YEARS if k != y]) for y in my.YEARS}}
    for name, v in versions.items():
        if not my.verdict(my.summary(v), my.summary(main, my.YEARS)).iloc[:3].all():
            raise ValueError(f"the reasons don't hold in version {name}: the page says they do")
    return {"groups": pd.DataFrame({k: my.summary(main, v) for k, v in my.groups(main).items()}).T,
            "versions": pd.DataFrame({k: my.summary(v) for k, v in versions.items()}).T,
            "steps_hours": my.hours_by_step(main).mean()}


def grid_sim_alone(gs):
    """Hours short by year, when they fall, how much is missing and how hard the backup works. By the hour, each year on its own."""
    years, short, rows, unmet, demand, backup = my.grid_sim_years(), [], {}, 0.0, 0.0, {}
    preset = gridsim.load()[1]["presets"][gridsim.PRESET]["settings"]
    firm = {x["technology"]: x["capacity_gw"] * x["availability"] for x in preset["plant"]}
    first = gs.plant - firm["low_carbon_dispatchable"]         # other plant is taken to run before the backup
    for y, x in years.items():
        log = run(x["gs_demand"].values, x["gs_supply"].values, gs, step=1, detail=True)
        u = log["unmet"]
        rows[y] = hours_short(u, 1)
        short.append(pd.Series(u, index=x.index)[u > 1e-6])
        unmet, demand = unmet + u.sum(), demand + x["gs_demand"].sum()
        backup[y] = np.clip(log["plant"] - first, 0, None).sum() / 1000
    short, backup = pd.concat(short), pd.Series(backup)
    winter = short.index.month.isin([11, 12, 1, 2, 3]).mean()
    return pd.DataFrame({"year": list(rows), "hours": list(rows.values())}), {
        "winter_percent": 100 * winter, "unmet_percent": 100 * unmet / demand, "unmet_twh": unmet / 1000 / len(years),
        "backup_twh": backup.mean(), "backup_twh_most": backup.max(), "backup_twh_most_year": int(backup.idxmax())}


def cold_lines(data, w, trial):
    """GW above a day at 18C, at the same time of year."""
    q = st.daily(data, w["temp_recorded"])
    q = q[~q.index.duplicated()].join(my.calendar(w), how="inner")
    x = np.arange(-6.0, 18.01, 0.5)
    out = pd.DataFrame({"temperature": x})
    for name, c in (("ccc", "ccc_demand"), ("grid_sim", "gs_demand")):
        out[name] = my.split_fit(q["temperature"], q["season"], q[c], q[my.OFF].values)[0](x)
    for size, services in ht.SERVICES_TWH.items():
        out[f"trial_{size}"] = my.responses(data, w, trial, services)["trial"][0](x)
    return out


def slopes(lines):
    v = lines.set_index("temperature")
    at5 = {c: (v.loc[-5.0, c] - v.loc[3.0, c]) / 8 for c in v}
    return {"3 to 12C": (v.loc[3.0] - v.loc[12.0]) / 9, "-5 to 3C": at5}


def week(data, gs):
    x = data[2010]
    after = st.after_flexibility(x, gs)
    out = pd.DataFrame({"ccc_demand": after["CCC"], "gs_demand": after["Grid Sim"], "ccc_supply": x["ccc_supply"], "gs_supply": x["gs_supply"],
                        "ccc_unmet": x["ccc_unmet"].where(x["ccc_unmet"] > 0.05, 0.0), "gs_unmet": st.simulate(x, gs, st.STEPS)}, index=x.index)
    return out.loc[WEEK[0]:WEEK[1]].reset_index().rename(columns={"index": "time_utc"})


def checks(w, pub, data, gs):
    """How the models and the estimate do against published figures."""
    d, info = gridsim.load()
    preset = info["presets"][gridsim.PRESET]
    ours = {k: hours_short(run(d["demand_gw"].values, gridsim.renewables(d, preset), gridsim.settings(preset, k))) / 40 for k in gridsim.PUBLISHED}
    est, table = my.estimates(w, pub), st.every_combination(data, gs)
    held_out = my.shares(my.repeat(data, gs, est, heating=False)).mean()
    base = 100 * st.contributions(table)["share of the gap"][st.STEPS]
    return {"grid_sim_ours": ours, "grid_sim_published": gridsim.PUBLISHED, "ccc": st.against_ccc(data, gs),
            "cold_days": my.cold_summary(my.daily_test(est, w, pub)), "wind_match": my.wind_match(est, pub),
            "shares_published": base, "shares_held_out": held_out}


def main():
    w, pub, trial, by_hour = my.weather(), my.published(), ht.trial(), wd.load()
    data, gs = st.inputs()
    print("Hours short, Grid Sim alone...")
    years, alone = grid_sim_alone(gs)
    print("36 years (several minutes)...")
    out = {"grid_sim": alone, **many_years(w, pub, data, gs)}
    print("Heat pumps...")
    lines = cold_lines(data, w, trial)
    within = wd.season_test(data, gs, w, trial, by_hour)
    within.index = [" | ".join(k) for k in within.index]
    out.update(slopes=slopes(lines), finding_3=my.finding_3(data, gs, w, trial), within_day=within,
               homes=int(trial["home"].nunique()), gs_peak_1987=data[1987]["gs_demand"].max(),
               gs_peak_1987_after=st.after_flexibility(data[1987], gs)["Grid Sim"].max(),
               ccc_peak_1987=st.after_flexibility(data[1987], gs)["CCC"].max(),
               imports={"ccc": st.CCC_IMPORTS, "grid_sim": gs.imports},
               ccc_backup_twh={y: x["backup"] for y, x in backup_ccc().items()})
    out["heating_scaled"] = heating_scaled(data, gs, w, trial)
    out["extra_backup"], out["cold_kept"] = extra_backup(data, gs, w, trial), cold_kept(data, gs, w, trial)
    out["backup_needed"], out["daily_amounts"] = backup_needed(data, gs, w, trial), daily_amounts(data, gs)
    print("Europe...")
    e = europe.load()
    out["europe"], out["europe_count"] = europe.compare(e, europe.short_hours(gs))
    out["ccc_short"] = ccc_short(e)
    print("Checks...")
    out["checks"] = checks(w, pub, data, gs)
    save(years, "page_years")
    save(lines, "page_cold")
    save(week(data, gs), "page_week")
    (OUT / "page_numbers.json").write_text(json.dumps(plain(out), indent=1))
    print("Saved page_numbers.json")


def heating_scaled(data, gs, w, trial):
    """Hours short, three-year average, with the CCC's other assumptions, if homes need less or more electricity for heating."""
    def hours(homes, swap):
        x = my.retime_with_season(data, w, trial, swap_season=swap, homes=homes)[0]
        return np.mean([hours_short(st.simulate(v, gs, []), 1) for v in x.values()])
    return {f"{homes:.1f}": [hours(homes, swap) for swap in (False, True)] for homes in (0.9, 1.0, 1.1)}


def average_short(data, gs, swapped=(), **k):
    return np.mean([hours_short(st.simulate(x, gs, swapped, **k), 1) for x in data.values()])


def extra_backup(data, gs, w, trial):
    """Hours short with the trial homes' pattern of heating and the CCC's other assumptions, if the plan had more backup.

    The CCC sized its backup for its own demand, so changing demand alone is a harsh test of its plan. GW is output at
    its highest; both ways of handling the season are given.
    """
    made = [my.retime_with_season(data, w, trial, swap_season=swap)[0] for swap in (False, True)]
    out = {str(gw): [average_short(x, gs, backup=st.CCC_BACKUP + gw) for x in made] for gw in (0, 20)}
    out["2010, 20"] = [average_short({2010: x[2010]}, gs, backup=st.CCC_BACKUP + 20) for x in made]
    return out


def backup_needed(data, gs, w, trial):
    """Extra backup, GW, that brings the trial homes' pattern back to the hours short of the CCC's own demand in this model.

    The extra is output that never breaks down. One pair for each figure for offices and shops, by how season is handled.
    """
    target, out = average_short(data, gs), {}
    for size, services in ht.SERVICES_TWH.items():
        out[size] = []
        for swap in (False, True):
            x, low, high = my.retime_with_season(data, w, trial, services, swap)[0], 0.0, 60.0
            for _ in range(10):
                mid = (low + high) / 2
                if average_short(x, gs, backup=st.CCC_BACKUP + mid) > target + 1e-6:
                    low = mid
                else:
                    high = mid
            out[size].append(high)
    return {"target": target, "gw": out}


def cold_kept(data, gs, w, trial):
    """The same test with part of the CCC's own response to cold kept as well, since not all of it is heating."""
    made, cold = my.retime_with_season(data, w, trial)[0], my.responses(data, w, trial)["ccc"][0]
    daily, out = w["temp_recorded"].resample("D").mean(), {}
    for share in (0.25, 0.5):
        x = {y: v.assign(ccc_demand=v["ccc_demand"].values + share * cold(daily.reindex(v.index.normalize()).values)) for y, v in made.items()}
        level = (data[2012]["ccc_demand"].sum() - x[2012]["ccc_demand"].sum()) / len(x[2012])
        out[str(share)] = average_short({y: v.assign(ccc_demand=v["ccc_demand"] + level) for y, v in x.items()}, gs)
    return out


def daily_amounts(data, gs):
    """How much of the demand step comes from how much is used each day, in %, rather than when in the day.

    Gives the CCC's demand Grid Sim's average for each day and keeps the CCC's pattern within it. "average" weights the
    settings of the other four steps as staircase.contributions() does; "range" is with all four the CCC's, then Grid Sim's.
    """
    made, others = {}, [s for s in st.STEPS if s != "demand"]
    for y, x in data.items():
        after, day = st.after_flexibility(x, gs), np.arange(len(x)) // 24
        gap = after["Grid Sim"].groupby(day).transform("mean").values - after["CCC"].groupby(day).transform("mean").values
        made[y] = x.assign(ccc_demand=x["ccc_demand"].values + gap)
    part, whole, ends = 0.0, 0.0, []
    for n in range(len(others) + 1):
        for k in combinations(others, n):
            low = average_short(data, gs, k)
            a, b = average_short(made, gs, k) - low, average_short(data, gs, [*k, "demand"]) - low
            weight = factorial(n) * factorial(len(others) - n) / factorial(len(others) + 1)
            part, whole = part + weight * a, whole + weight * b
            if n in (0, len(others)):
                ends.append(100 * a / b)
    return {"average": 100 * part / whole, "range": ends}


def ccc_short(e):
    """The hours when the CCC's own results are short: what the cables delivered, and which neighbours were cold and still."""
    import duckdb
    d = duckdb.sql(f"""SELECT time_utc, imports FROM '{(OUT / 'ccc_hourly.parquet').as_posix()}'
                       WHERE year = 2050 AND unmet_gw > 0.05 ORDER BY 1""").df().set_index("time_utc")
    return {"hours": len(d), "imports_least": d["imports"].min(),
            "cold_and_still": {name: 100 * europe.cold_and_still(e, c)[2].reindex(d.index).mean() for c, name in europe.NEIGHBOURS.items()}}


def backup_ccc():
    """TWh a year from the CCC's low-carbon backup in its three weather years."""
    import duckdb
    d = duckdb.sql(f"""SELECT weather_year, sum(low_carbon_backup) / 1000 AS backup FROM '{(OUT / 'ccc_hourly.parquet').as_posix()}'
                       WHERE year = 2050 GROUP BY 1 ORDER BY 1""").df()
    return d.set_index("weather_year").to_dict("index")


if __name__ == "__main__":
    main()
