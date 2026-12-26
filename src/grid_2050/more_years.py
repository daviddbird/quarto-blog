"""Estimate the CCC's 2050 demand, wind and solar for weather years it didn't publish, and test the estimate.

The CCC published three weather years. Comparing the studies over 1985-2020 needs the CCC's side for the other 33.
This estimates each hourly series from the Reading weather data, using the published years as the examples:

* demand   flexible car charging is taken off, then each hour of the day is fitted to that day's temperature, the two
           days before, the time of year, the weekday and holidays. A fitted line is too smooth, and shortages come from
           extremes, so the fit's misses on a similar day are added back, a whole day at a time, at random
* cars     each week's charging goes in the hours with most spare wind and solar
* wind     Reading's output, matched by rank to the CCC's: the stillest 1% of hours in one becomes the stillest 1% in
           the other, and so on. No misses are added, because this keeps the CCC's spread. Two versions:
           "uk" uses Reading's UK series for present and proposed wind farms, with the 2050 capacity
           "regions" weights Reading's 12 regions and 16 sea areas to fit the CCC's output, with no negative weights
* solar    Reading's output, scaled in each month to the CCC's
* hydro    the CCC's average for the month
* heating  the published schedule can't be used in other years. Run with none, and with the CCC's highest daily amount

These are estimates of the CCC's inputs, not results from its model. compare() uses them for the years the CCC didn't publish.

Tests: each published year is predicted from the other two, so nothing is tested on data it was fitted to. The pass
marks below were set on 26 December 2026, before any test was run. The first run passed them without holidays, which were
then added because its largest misses were bank holidays and Christmas week. Run it without them: HOLIDAYS = False.
"uk" wind was tested first and passed too, but was wrong in the same direction in all three years: see combinations_test().
"regions" was added because of that.
"""
import duckdb
import numpy as np
import pandas as pd
from dateutil.easter import easter

from src.grid_2050 import gridsim
from src.grid_2050 import heating as ht
from src.grid_2050 import staircase as st
from src.grid_2050.ccc import clock
from src.grid_2050.fetch import OUT
from src.grid_2050.model import hours_short, run

YEARS = st.YEARS
PASS_DEMAND_GW = 2.0        # average miss on days below COLD
PASS_SHARE_POINTS = 5.0     # each step's share of the gap against the published years' own
COLD = 3.0

FLEET = {"wind_offshore_proposed": 125.0, "wind_onshore_proposed": 37.41}       # GW, the same in both studies
KNOTS = [0, 4, 8, 12, 16]   # degrees C at which the demand line can bend; flat above the last
SIMILAR = 20                # misses are borrowed from one of this many most similar days
CAR_LIMIT = 32.6            # GW, the CCC's highest flexible car charging
HEAT_LIMIT, HEAT_DAY = 13.8, 57.2       # GW and GWh a day, the most heating the CCC's results move
DRAWS = 20
HOLIDAYS = True
OFF = ["saturday", "sunday", "holiday", "festive"]


def weather():
    """The Reading series from just before 1985: UK totals, and wind by region ("on_") and sea area ("off_")."""
    def read(name, prefix=""):
        d = duckdb.sql(f"SELECT * FROM '{(OUT / (name + '.parquet')).as_posix()}' WHERE time_utc >= '1984-12-20' ORDER BY time_utc").df()
        return d.set_index("time_utc").add_prefix(prefix)
    w = pd.concat([read("weather_uk"), read("wind_onshore_regions", "on_"), read("wind_offshore_zones", "off_")], axis=1)
    return w.drop(columns=[c for c in w if c.startswith("off_") and w[c].max() == 0])       # Fisher is empty


def published():
    """The CCC's 2050 hourly results, with car charging taken off demand."""
    c = duckdb.sql(f"SELECT * FROM '{(OUT / 'ccc_hourly.parquet').as_posix()}' WHERE year = 2050 ORDER BY weather_year, hour").df()
    return {int(y): pd.DataFrame({
        "demand": (x["demand"] - x["ev_flexible"]).values, "cars": x["ev_flexible"].values, "solar": x["solar"].values,
        "wind": (x["wind_onshore"] + x["wind_offshore"]).values,
        "on": x["wind_onshore"].values, "off": x["wind_offshore"].values, "hydro": x["hydro"].values,
        "heat_flex": x["heat_flex"].values}) for y, x in c.groupby("weather_year")}


def frame(year, w):
    """The weather in each of the year's 8,760 hours, on the CCC's clock."""
    t = pd.Series(clock(year))
    t = pd.DatetimeIndex(t.where(t.notna(), t.shift(1) + pd.Timedelta(hours=1)))
    ahead = t + pd.Timedelta(hours=1)
    reading = sum(gw * w[c] for c, gw in FLEET.items())
    # Reading gives wind on the hour, so average the two ends; its solar covers the hour before the label
    out = pd.DataFrame({"reading_wind": (reading.reindex(t).values + reading.reindex(ahead).values) / 2,
                        "reading_solar": w["solar_area_average"].reindex(ahead).values,
                        "temperature": w["temp_recorded"].reindex(t).values}, index=pd.DatetimeIndex(t, name="time_utc"))
    places = [c for c in w if c.startswith(("on_", "off_"))]
    out[places] = (w[places].reindex(t).values + w[places].reindex(ahead).values) / 2
    if out.isna().any().any():
        raise ValueError(f"weather missing in {year}")
    out["day"] = np.arange(8760) // 24
    out["month"] = (pd.Timestamp(year, 1, 1) + pd.to_timedelta(out["day"].values, unit="D")).month
    return out


def bank_holidays(year):
    """England and Wales, by today's rules, without one-off extra days or Christmas, which days() handles."""
    day, ts = pd.Timedelta(days=1), pd.Timestamp

    def monday(d, last=False):
        return d - d.dayofweek * day if last else d + (-d.dayofweek % 7) * day
    sunday = ts(easter(year))
    out = [sunday - 2 * day, sunday + day, monday(ts(year, 5, 1)), monday(ts(year, 5, 31), last=True), monday(ts(year, 8, 31), last=True)]
    return out + ([monday(ts(year, 1, 1))] if ts(year, 1, 1).dayofweek > 4 else [])


def days(year, f, w):
    """One row per day: temperature that day and over the two days before, time of year and weekday."""
    date = pd.date_range(f"{year}-01-01", periods=365)
    daily = w["temp_recorded"].resample("D").mean()
    before = (daily.reindex(date - pd.Timedelta(days=1)).values + daily.reindex(date - pd.Timedelta(days=2)).values) / 2
    weekday = date.dayofweek < 5
    festive = ((date.month == 12) & (date.day >= 24)) | ((date.month == 1) & (date.day == 1))
    return pd.DataFrame({"temperature": f.groupby("day")["temperature"].mean().values, "before": before,
                         "season": 2 * np.pi * (date.dayofyear.values - 1) / 365.25,
                         "saturday": (date.dayofweek == 5).astype(float), "sunday": (date.dayofweek == 6).astype(float),
                         "holiday": (weekday & date.isin(bank_holidays(year)) & ~festive).astype(float),
                         "festive": (weekday & festive).astype(float)}, index=date)


def _terms(d):
    t, b = np.minimum(d["temperature"].values, KNOTS[-1]), np.minimum(d["before"].values, KNOTS[-1])
    s = d["season"].values
    off = [d["saturday"], d["sunday"]] + ([d["holiday"], d["festive"]] if HOLIDAYS else [])
    return np.column_stack([np.ones(len(d))] + [np.maximum(k - t, 0) for k in KNOTS]
                           + [KNOTS[-1] - b, np.cos(s), np.sin(s), np.cos(2 * s), np.sin(2 * s)] + off)


def weights(x, y, sweeps=2000):
    """Least squares with no negative weights."""
    a, b, c = x.T @ x, x.T @ y, np.zeros(x.shape[1])
    for _ in range(sweeps):
        for j in range(len(c)):
            c[j] = max(0.0, c[j] + (b[j] - a[j] @ c) / a[j, j])
    return c


class Estimate:
    """Fitted to some of the published years; year() then gives any year as staircase.simulate() needs it."""

    def __init__(self, fit_to, w, pub, wind="regions"):
        if wind not in ("regions", "uk"):
            raise ValueError(f"unknown wind: {wind}")
        self.w = w
        frames = {y: frame(y, w) for y in fit_to}
        d = pd.concat([days(y, frames[y], w) for y in fit_to])
        load = np.vstack([pub[y]["demand"].values.reshape(365, 24) for y in fit_to])
        self.coefficients = np.linalg.lstsq(_terms(d), load, rcond=None)[0]
        self.misses, self.examples = load - _terms(d) @ self.coefficients, d
        f, p = pd.concat(frames.values(), ignore_index=True), pd.concat([pub[y] for y in fit_to], ignore_index=True)
        self.places = {}
        if wind == "regions":
            for kind in ("on", "off"):
                names = [c for c in f if c.startswith(kind + "_")]
                self.places[kind] = pd.Series(weights(f[names].values, p[kind].values), index=names)
        self.wind_from, self.wind_to = np.sort(self.raw_wind(f)), np.sort(p["wind"].values)
        self.solar_scale = p["solar"].groupby(f["month"]).sum() / f["reading_solar"].groupby(f["month"]).sum()
        self.solar_most = p["solar"].max()
        self.hydro = p["hydro"].groupby(f["month"]).mean()
        self.cars_week = p["cars"].groupby(f["month"]).mean() * 168

    def raw_wind(self, f):
        """GW, before matching by rank."""
        if not self.places:
            return f["reading_wind"].values
        return sum(f[k.index].values @ k.values for k in self.places.values())

    def wind(self, f):
        return np.interp(self.raw_wind(f), self.wind_from, self.wind_to)

    def demand(self, d, rng=None):
        """Hourly demand before flexible cars. With rng, misses from similar days are added back."""
        out = _terms(d) @ self.coefficients
        if rng is not None:
            e = self.examples
            for i, (t, s) in enumerate(zip(d["temperature"], d["season"])):
                apart = np.abs(np.angle(np.exp(1j * (e["season"].values - s)))) * 365.25 / 2 / np.pi
                far = np.abs(e["temperature"].values - t) / 2 + apart / 30      # 2C counts the same as 30 days
                out[i] += self.misses[rng.choice(np.argpartition(far, SIMILAR)[:SIMILAR])]
        return out.ravel()

    def year(self, year, rng=None, heating=True):
        f = frame(year, self.w)
        demand = self.demand(days(year, f, self.w), rng)
        wind = self.wind(f)
        solar = np.minimum(f["reading_solar"].values * f["month"].map(self.solar_scale).values, self.solar_most)
        spare = wind + solar - demand
        cars = place_cars(spare, f["month"].map(self.cars_week).values)
        out = pd.DataFrame({"ccc_demand": demand + cars, "ccc_supply": wind + solar,
                            "ccc_hydro": f["month"].map(self.hydro).values}, index=f.index)
        out["ccc_heat_flex"] = move_heating(cars - spare) if heating else 0.0
        return out


def place_cars(spare, week_total, limit=CAR_LIMIT):
    """Fill the hours with most spare power first, to a level, until the week's charging is done."""
    out = np.zeros(len(spare))
    for a in range(0, len(spare), 168):
        x = spare[a:a + 168]
        want = week_total[a:a + 168].mean() * len(x) / 168
        low, high = x.min() - limit - 1, x.max()
        for _ in range(50):
            level = (low + high) / 2
            if np.clip(x - level, 0, limit).sum() > want:
                low = level
            else:
                high = level
        out[a:a + 168] = np.clip(x - high, 0, limit)
    return out


def move_heating(net, limit=HEAT_LIMIT, energy=HEAT_DAY):
    """Heating supplied from store in each hour (negative when storing), from each day's peak to its trough.

    net is demand less wind and solar, the load a flexible system would want to level.
    """
    out = np.zeros(len(net))
    for a in range(0, len(net), 24):
        x = net[a:a + 24]

        def level(amount, low, high):       # the level at which `amount` GWh is moved
            for _ in range(50):
                mid = (low + high) / 2
                if amount(mid):
                    low = mid
                else:
                    high = mid
            return (low + high) / 2

        def cut(v):
            return np.clip(x - v, 0, limit)

        def fill(v):
            return np.clip(v - x, 0, limit)

        meet = level(lambda v: cut(v).sum() > fill(v).sum(), x.min(), x.max())     # as flat as it can get
        total = min(cut(meet).sum(), fill(meet).sum(), energy)
        top = level(lambda v: cut(v).sum() > total, x.min(), x.max())
        bottom = level(lambda v: fill(v).sum() < total, x.min(), x.max())
        out[a:a + 24] = cut(top) - fill(bottom)
    return out


# ---------- tests on the published years ----------

def estimates(w, pub, held_out=True, wind="regions"):
    """One estimate per published year: from the other two if held_out, otherwise from all three."""
    return {y: Estimate([k for k in YEARS if k != y] if held_out else YEARS, w, pub, wind) for y in YEARS}


def daily_test(est, w, pub):
    """Estimated less published demand, GW, as a daily average before flexible cars, without borrowed misses."""
    out = []
    for y in YEARS:
        d = days(y, frame(y, w), w)
        out.append(d.assign(weather_year=y, ccc=pub[y]["demand"].values.reshape(365, 24).mean(axis=1),
                            estimate=est[y].demand(d).reshape(365, 24).mean(axis=1)))
    out = pd.concat(out)
    return out.assign(miss=out["estimate"] - out["ccc"])


def cold_summary(t):
    c = t[t["temperature"] < COLD]

    def row(x):
        return pd.Series({"days": len(x), "average miss": x["miss"].mean(), "typical size of a day's miss": x["miss"].abs().mean(),
                          "largest too low": x["miss"].min(), "largest too high": x["miss"].max()})
    return pd.DataFrame({**{y: row(c[c["weather_year"] == y]) for y in YEARS}, "all": row(c)}).T


PARTS = {"demand": "ccc_demand", "wind and solar": "ccc_supply", "hydro": "ccc_hydro", "heating": "ccc_heat_flex"}


def replace_parts(data, made, parts):
    """The published years with some of the CCC's series replaced by the estimates."""
    return {y: x.assign(**{PARTS[p]: made[y][PARTS[p]].values for p in parts}) for y, x in data.items()}


def repeat(data, gs, est, parts=tuple(PARTS), draws=DRAWS, heating=True, seed=2050):
    """All 32 combinations with estimated series, for each random draw. One table per draw, for staircase.contributions()."""
    tables = []
    for i in range(draws):
        made = {y: est[y].year(y, np.random.default_rng([seed, i, y]), heating) for y in data}
        tables.append(st.every_combination(replace_parts(data, made, parts), gs))
    return tables


def shares(tables):
    """Share of the gap for each step in %, one row per draw."""
    return pd.DataFrame([100 * st.contributions(t)["share of the gap"] for t in tables])[st.STEPS].reset_index(drop=True)


def pass_marks(cold, table, runs):
    """The marks set in advance. runs is {name: tables from repeat()}."""
    base = 100 * st.contributions(table)["share of the gap"][st.STEPS]
    miss = cold.loc["all", "average miss"]
    rows = [("Cold days: average miss, GW", miss, PASS_DEMAND_GW, abs(miss) < PASS_DEMAND_GW)]
    for name, tables in runs.items():
        s = shares(tables).mean()
        worst = (s - base).abs().max()
        rows.append((f"Shares, {name}: largest difference, points", worst, PASS_SHARE_POINTS, worst <= PASS_SHARE_POINTS))
        same = list(s.sort_values().index) == list(base.sort_values().index)
        rows.append((f"Shares, {name}: same order", np.nan, np.nan, same))
    return pd.DataFrame(rows, columns=["test", "result", "mark", "passed"]).set_index("test")


def combinations_test(table, tables):
    """Hours short in all 32 combinations, published against estimated, averaged over the years and draws.

    Shares can agree because errors cancel. This can't.
    """
    rows = []
    for k, v in table.items():
        rests = [n for n in ("demand", "wind") if n not in k]
        rows.append({"set Grid Sim's way": ", ".join(s for s in st.STEPS if s in k) or "nothing",
                     "tests": " and ".join(rests) or "neither", "published": np.mean(list(v.values())),
                     "estimated": np.mean([np.mean(list(t[k].values())) for t in tables]),
                     **{f"{y} difference": np.mean([t[k][y] for t in tables]) - v[y] for y in v}})
    d = pd.DataFrame(rows).set_index("set Grid Sim's way")
    d.insert(3, "difference", d["estimated"] - d["published"])
    return d


def shares_by_year(table, tables):
    """Demand's share and the others' in each year on its own, in %: published, then estimated."""
    def one(t, y):
        return 100 * st.contributions({k: {y: v[y]} for k, v in t.items()})["share of the gap"][st.STEPS]
    return pd.DataFrame({(y, kind): one(table, y) if kind == "published" else pd.DataFrame([one(t, y) for t in tables]).mean()
                         for y in YEARS for kind in ("published", "estimated")}).T


def wind_match(est, pub):
    """Correlation between estimated and published wind, by the hour and by the day."""
    rows = {}
    for y in YEARS:
        a, b = est[y].wind(frame(y, est[y].w)), pub[y]["wind"].values
        rows[y] = {"by hour": np.corrcoef(a, b)[0, 1],
                   "by day": np.corrcoef(a.reshape(365, 24).mean(axis=1), b.reshape(365, 24).mean(axis=1))[0, 1]}
    return pd.DataFrame(rows).T


def still_test(est, pub):
    """How often wind and solar are low, and the worst week, in the published results and the estimates."""
    rows = {}
    for y in YEARS:
        made = est[y].year(y)
        f = frame(y, est[y].w)
        cold = (f.groupby("day")["temperature"].transform("mean") < COLD).values
        for name, x in (("published", (pub[y]["wind"] + pub[y]["solar"]).values), ("estimated", made["ccc_supply"].values)):
            rows[(y, name)] = {"average GW": x.mean(), "hours under 10 GW": (x < 10).sum(), "hours under 20 GW": (x < 20).sum(),
                               "average GW, cold days": x[cold].mean(), "hours under 20 GW, cold days": (x[cold] < 20).sum(),
                               "worst week, average GW": pd.Series(x).rolling(168).mean().min()}
    return pd.DataFrame(rows).T


def grid_sim_end(years=range(1985, 2021)):
    """Grid Sim's own hours short: as published, then by the hour with each year on its own, as staircase.py does it."""
    d, info = gridsim.load()
    preset, s = info["presets"][gridsim.PRESET], gridsim.settings(info["presets"][gridsim.PRESET])
    supply = gridsim.renewables(d, preset)
    unmet = pd.Series(run(d["demand_gw"].values, supply, s), index=d.index)
    h = pd.DataFrame({"gs_demand": d["demand_gw"].astype("float64"), "gs_supply": supply}).resample("h").mean()
    rows = {}
    for y in years:
        t = pd.Series(clock(y))
        x = h.reindex(t.where(t.notna(), t.shift(1) + pd.Timedelta(hours=1)))
        rows[y] = {"half-hourly, all years in one run": hours_short(unmet[unmet.index.year == y].values),
                   "hourly, each year on its own": hours_short(st.simulate(x, s, st.STEPS), 1)}
    return pd.DataFrame(rows).T


def seasonal_response(data, w, trial):
    """GW more for each degree colder in each study, and watts per trial home, without and with the time of year.

    Cold days are mostly in midwinter, when demand is higher for other reasons, so leaving out the season may credit
    temperature with some of the season's effect. With the season, weekends and holidays are allowed for too.
    """
    q = st.daily(data, w["temp_recorded"])
    q = q[~q.index.duplicated()]
    extra = pd.concat([days(y, frame(y, w), w) for y in YEARS])[["season", "saturday", "sunday", "holiday", "festive"]].reindex(q.index)
    q = q[extra.notna().all(axis=1)].join(extra)
    homes = trial.assign(season=2 * np.pi * (pd.to_datetime(trial["day"]).dt.dayofyear - 1) / 365.25)

    def slopes(t, value, season=None, others=None):
        b = [ht._bends(t)]
        if season is not None:
            b += [np.column_stack([f(k * season) for k in (1, 2) for f in (np.cos, np.sin)])]
        if others is not None:
            b += [others]
        c = np.linalg.lstsq(np.column_stack(b), value, rcond=None)[0][:len(ht.KNOTS) + 1]
        at = {v: float(ht._bends(np.array([float(v)]))[0] @ c) for v in (-5, 3, 12)}
        return (at[3] - at[12]) / 9, (at[-5] - at[3]) / 8

    off = q[["saturday", "sunday", "holiday", "festive"]].values
    rows = {}
    for name, c in (("CCC, GW", "ccc_demand"), ("Grid Sim, GW", "gs_demand")):
        rows[name] = slopes(q["temperature"], q[c].values) + slopes(q["temperature"], q[c].values, q["season"].values, off)
    kwh = homes["electricity"].values * 1000 / 24
    rows["Trial, watts a home"] = slopes(homes["temperature"], kwh) + slopes(homes["temperature"], kwh, homes["season"].values)
    return pd.DataFrame(rows, index=pd.MultiIndex.from_product([["temperature only", "with time of year"], ["3 to 12C", "-5 to 3C"]])).T



def _seasons(season):
    return np.column_stack([f(k * season) for k in (1, 2) for f in (np.cos, np.sin)])


def split_fit(temperature, season, value, others=None):
    """Fit temperature and time of year together. Returns two functions: what each adds, with temperature's above a warm day."""
    a, b = ht._bends(temperature), _seasons(np.asarray(season))
    c = np.linalg.lstsq(np.column_stack([a, b] + ([] if others is None else [others])), np.asarray(value, dtype="float64"), rcond=None)[0]
    n = a.shape[1]
    warm = (ht._bends(np.array([ht.WARM])) @ c[:n])[0]
    return (lambda t: ht._bends(t) @ c[:n] - warm), (lambda s: _seasons(np.asarray(s)) @ c[n:n + 4]), warm


def day_season(when):
    """Time of year as an angle, for each date."""
    return 2 * np.pi * (pd.DatetimeIndex(when).dayofyear.values - 1) / 365.25


def calendar(w):
    """Time of year, weekends and holidays for each day of the published years."""
    return pd.concat([days(y, frame(y, w), w) for y in YEARS])[["season"] + OFF]


def responses(data, w, trial, services=ht.SERVICES_TWH["middle"], homes=1.0):
    """What cold and time of year each add to demand, GW: {"ccc" or "trial": (cold, season)}, as functions.

    homes scales the CCC's electricity for heating homes.
    """
    q = st.daily(data, w["temp_recorded"])
    q = q[~q.index.duplicated()].join(calendar(w), how="inner")
    ccc_cold, ccc_season, _ = split_fit(q["temperature"], q["season"], q["ccc_demand"], q[OFF].values)
    home_cold, home_season, warm = split_fit(trial["temperature"], day_season(trial["day"]), trial["electricity"])
    y2012 = w["temp_recorded"]["2012"].resample("D").mean()
    used = home_cold(y2012.values) + home_season(day_season(y2012.index)) + warm
    gw = (homes * ht.homes_twh() + services) * 1e9 / used.sum() / 24 / 1e6 * ht.losses()        # GW for each kWh a day per home
    return {"ccc": (ccc_cold, ccc_season), "trial": (lambda t: gw * home_cold(t), lambda s: gw * home_season(s))}


def retime_with_season(data, w, trial, services=ht.SERVICES_TWH["middle"], swap_season=False, homes=1.0):
    """heating.retime(), but with cold weather and time of year told apart in both the CCC's demand and the trial.

    By default only the response to cold is swapped and the CCC's own seasonal pattern stays. With swap_season, the
    trial's seasonal pattern replaces the CCC's too. That is too much, because some of the CCC's isn't heating (lighting,
    for example), so the two versions sit either side of the right answer for the season.

    homes=0.9 is a Britain whose homes need 10% less electricity for heating than the CCC expects, with all else the same.
    """
    r = responses(data, w, trial, services, homes)
    (ccc_cold, ccc_season), (cold, season) = r["ccc"], r["trial"]
    daily, out = w["temp_recorded"].resample("D").mean(), {}
    for y, x in data.items():
        day = x.index.normalize()
        t, s = daily.reindex(day).values, day_season(day)
        new = x["ccc_demand"].values - ccc_cold(t) + cold(t)
        if swap_season:
            new = new - ccc_season(s) + season(s)
        out[y] = x.assign(ccc_demand=new)
    level = (data[2012]["ccc_demand"].sum() - out[2012]["ccc_demand"].sum()) / len(out[2012])
    level += (homes - 1) * ht.homes_twh() * ht.losses() * 1000 / len(out[2012])         # GW: the year's total moves too
    slope = {"3 to 12C": (cold([3.0])[0] - cold([12.0])[0]) / 9, "-5 to 3C": (cold([-5.0])[0] - cold([3.0])[0]) / 8}
    return {y: x.assign(ccc_demand=x["ccc_demand"] + level) for y, x in out.items()}, slope


def finding_3(data, gs, w, trial):
    """Hours short, average of the three years, by whose demand is used, as before and with time of year allowed for."""
    q = st.daily(data, w["temp_recorded"])
    others = {"CCC's other assumptions": [], "Grid Sim's other assumptions": ["imports", "wind", "storage", "plant"]}

    def row(x, slope=None, demand=()):
        hours = {k: np.mean([hours_short(st.simulate(v, gs, list(demand) + steps), 1) for v in x.values()]) for k, steps in others.items()}
        return {**hours, "1987 peak, GW": x[1987]["gs_demand" if demand else "ccc_demand"].max(), **(slope or {})}
    rows = {"CCC": row(data)}
    for name, services in ht.SERVICES_TWH.items():
        old, r = ht.retime(data, q, w["temp_recorded"], trial, services)
        slope = {"3 to 12C": (r([3])[0] - r([12])[0]) / 9, "-5 to 3C": (r([-5])[0] - r([3])[0]) / 8}
        rows[f"Trial, {name}: temperature only (as first done)"] = row(old, slope)
        rows[f"Trial, {name}: cold only, CCC's own season"] = row(*retime_with_season(data, w, trial, services))
        rows[f"Trial, {name}: cold and season both from the trial"] = row(*retime_with_season(data, w, trial, services, True))
    rows["Grid Sim"] = row(data, demand=["demand"])
    return pd.DataFrame(rows).T.rename(columns={"3 to 12C": "GW per degree, 3 to 12C", "-5 to 3C": "GW per degree, -5 to 3C"})


# ---------- 1985 to 2020 ----------

ALL_YEARS = list(range(1985, 2021))
HOLDS_POINTS = 10.0         # set in advance: demand's share must be this close to the three published years'


def grid_sim_years(years=ALL_YEARS):
    """Grid Sim's demand, wind and solar for each year, on the same 8,760 hours as staircase.inputs()."""
    d, info = gridsim.load()
    h = pd.DataFrame({"gs_demand": d["demand_gw"].astype("float64"),
                      "gs_supply": gridsim.renewables(d, info["presets"][gridsim.PRESET])}).resample("h").mean()
    out = {}
    for y in years:
        t = pd.Series(clock(y))
        out[y] = h.reindex(pd.DatetimeIndex(t.where(t.notna(), t.shift(1) + pd.Timedelta(hours=1)), name="time_utc"))
    return out


def compare(est, data, gs, heating=False, draws=5, published_too=True, seed=2050):
    """Hours short for all 32 combinations in every year, 1985-2020, averaged over the draws. One row per year.

    With published_too, the CCC's own series are used for the years it published. Otherwise every year is estimated.
    """
    theirs, rows = grid_sim_years(), {}
    for y in ALL_YEARS:
        if published_too and y in data:
            tables = [st.every_combination({y: data[y]}, gs)]
        else:
            tables = []
            for i in range(draws):
                made = est.year(y, np.random.default_rng([seed, i, y]), heating)
                x = theirs[y].assign(**{c: made[c].values for c in made})
                tables.append(st.every_combination({y: x}, gs))
        rows[y] = {k: np.mean([t[k][y] for t in tables]) for k in tables[0]}
    return pd.DataFrame(rows).T


def hours_by_step(hours):
    """Hours added by each step in each year, averaged over all 120 orders. Add up years before taking shares."""
    steps = {y: st.contributions({k: {y: v} for k, v in row.items()}) for y, row in hours.iterrows()}
    return pd.DataFrame({y: d["average of all orders"] for y, d in steps.items()}).T[st.STEPS]


def summary(hours, years=None):
    """Both ends and each step's share of the gap, in %, over a group of years."""
    x = hours if years is None else hours.loc[list(years)]
    step = hours_by_step(x).mean()
    return pd.Series({"years": len(x), "CCC end": x[frozenset()].mean(), "Grid Sim end": x[frozenset(st.STEPS)].mean(), **(100 * step / step.sum())})


def share_spread(hours, times=2000, seed=2050):
    """90% range of each share if the 36 years were drawn again at random, with repeats: how much the mix of years matters."""
    step = hours_by_step(hours).values
    pick = np.random.default_rng(seed).integers(0, len(step), (times, len(step)))
    total = step[pick].sum(axis=1)
    s = 100 * total / total.sum(axis=1, keepdims=True)
    return pd.DataFrame(np.percentile(s, [5, 95], axis=0), index=["low", "high"], columns=st.STEPS)


def groups(hours):
    """Published and other years, and the 36 split into thirds by Grid Sim's own hours short."""
    order = hours[frozenset(st.STEPS)].sort_values().index
    return {"all 36 years": ALL_YEARS, "the CCC's three": YEARS, "the other 33": [y for y in ALL_YEARS if y not in YEARS],
            "mildest 12": order[:12], "middle 12": order[12:24], "hardest 12": order[24:]}


def verdict(all_years, three):
    """Do the shares hold, by the rule set in advance?"""
    s = all_years[st.STEPS].astype(float)
    order = list(s.sort_values(ascending=False).index)
    gap = s["demand"] - three["demand"]
    return pd.Series({"demand is the largest": order[0] == "demand", "imports are second": order[1] == "imports",
                      f"demand within {HOLDS_POINTS:.0f} points": abs(gap) <= HOLDS_POINTS, "difference in demand's share, points": round(gap, 1)})
