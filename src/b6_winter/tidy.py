"""Tidy tables for the B6 winter page, built from the day files that fetch.py writes.

Shared by notebooks/b6-winter-explore.ipynb and projects/b6-winter/index.qmd, so the
notebook and the page use the same definitions:

* units()           one row per BM unit: fuel, plant, coordinates, north of B6 or not
* unit_periods()    accepted bids and offers per unit and half-hour, with SO flag and location
* north_daily()     turn-down north of B6 per day and fuel, split by who paid whom
* north_halfhourly() turn-down north of B6 per half-hour and fuel, with wind, price and B6
* context_daily()   wind output, wholesale price, B6 flow vs limit, NESO thermal cost per day

Accepted volumes (DISPTAV)
* Each unit, half-hour and side comes in four dataType rows (Original, Tagged,
  Original-Priced, Re-priced) used in Elexon's imbalance price calculation. Original alone
  misses much of the accepted volume: over winter 2025-26 it held 1.8 TWh of bids
  against 8.8 TWh in Tagged, and two-thirds of bid half-hours with a cashflow had no
  Original volume. Tagged is consistent with the cashflows (one price per unit and day)
  but is sometimes exactly 1 MWh below Original (de minimis tagging). So the volume used
  here is whichever of Original and Tagged is larger in size.

Sign conventions
* DISPTAV bid volumes are negative (turn-down); here down_mwh is the positive amount.
* EBOCF cashflows: positive = NESO pays the unit, negative = the unit pays NESO
  (checked against submitted BOD prices on 7 Dec 2026). For a bid, the unit pays NESO
  when its bid price is positive (it buys back power it had sold), and NESO pays the
  unit when the bid price is negative (typical for wind on windy, low-price days).
"""
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
D = ROOT / "data" / "interim" / "b6_winter"
GC = ROOT / "data" / "interim" / "grid_constraints"   # Power Station Dictionary lives here

B6_GROUP = "SCOTEX"
# B6 drawn as a straight line from the Solway Firth to Berwick, as on the grid constraints page
B6_LINE = [(-3.6, 54.56), (-3.05, 54.98), (-2.0, 55.78), (-1.2, 56.39)]
(_X1, _Y1), (_X2, _Y2) = B6_LINE[1], B6_LINE[2]

FUEL_GROUPS = {"CCGT": "Gas", "OCGT": "Gas", "WIND": "Wind", "PS": "Pumped storage",
               "NPSHYD": "Hydro", "NUCLEAR": "Nuclear", "BIOMASS": "Biomass",
               "COAL": "Other", "OIL": "Other", "OTHER": "Other"}
FUEL_ORDER = ["Gas", "Wind", "Pumped storage", "Hydro", "Battery", "Other"]

# Large units missing from the Power Station Dictionary, placed by hand. The first four come
# from the grid constraints page; add winter finds below with a source note.
MANUAL = [
    # bmUnit, plant name, latitude, longitude (None = copy from a plant already in the dictionary)
    ("T_SEEL-1", "Spalding", None, None),
    ("T_HUMR-2", "Immingham CHP", None, None),
    ("T_NNGAO-1", "Neart na Gaoithe", 56.27, -2.32),
    ("T_NNGAO-2", "Neart na Gaoithe", 56.27, -2.32),
    # Added for the winter page (biggest unlocated units, 1-10 Nov 2025). Approximate
    # coordinates: only the side of B6 matters here.
    ("T_KEAD-2", "Keadby", None, None),                       # Keadby 2, same site, Lincolnshire
    *[(f"T_SGRWO-{i}", "Seagreen Offshore Wind Farm", None, None) for i in range(1, 7)],
    *[(f"T_MOWWO-{i}", "Moray West", 58.10, -3.10) for i in range(1, 5)],   # next to Beatrice
    *[(f"T_VKNGW-{i}", "Viking", 60.30, -1.25) for i in range(1, 5)],       # Shetland
    *[(f"T_BLHLB-{i}", "Blackhillock battery", 57.53, -2.97) for i in range(1, 5)],  # Keith, Moray
    ("E_LITRB-1", "Little Raith battery", 56.10, -3.30),     # Fife
    # Added after the full winter run (biggest transmission units with no GSP group)
    *[(f"T_KILSB-{i}", "Kilmarnock South battery", 55.58, -4.45) for i in range(1, 7)],
    ("T_WISHB-1", "Wishaw battery", 55.77, -3.92),            # North Lanarkshire
    *[(f"T_NOKYW-{i}", "North Kyle", 55.35, -4.35) for i in range(1, 3)],  # East Ayrshire
    *[(f"T_HOWBO-{i}", "Hornsea 2", 53.88, 1.79) for i in range(1, 4)],     # off Yorkshire
]
# Embedded units (E_, 2__) have no coordinates but do carry a GSP group: the two Scottish
# groups lie entirely north of B6 and the rest entirely south, so use that when the
# dictionary and hand labels have nothing.
NORTH_GSP = {"_N", "_P"}   # North Scotland, South Scotland
PLANT_NAMES = {"Connahs Quay": "Connah's Quay", "Crauchan": "Cruachan"}

con = duckdb.connect()


def q(sql):
    return con.sql(sql).df()


def _files(name, start=None, end=None):
    """read_parquet over the day files of one dataset, limited to [start, end]."""
    paths = sorted((D / name).glob("*.parquet"))
    if start:
        paths = [p for p in paths if p.stem >= str(start)]
    if end:
        paths = [p for p in paths if p.stem <= str(end)]
    if not paths:
        raise FileNotFoundError(f"no {name} files for {start} to {end} in {D / name}")
    listed = ", ".join(f"'{p}'" for p in paths)
    return f"read_parquet([{listed}], union_by_name=true)"


def north_of_b6(lon, lat):
    if pd.isna(lon) or pd.isna(lat):
        return None
    return bool(lat > _Y1 + (lon - _X1) * (_Y2 - _Y1) / (_X2 - _X1))


def units():
    """BM units with fuel group, plant name, coordinates and side of B6."""
    u = q(f"SELECT elexonBmUnit AS bmUnit, fuelType, bmUnitName, leadPartyName, gspGroupId "
          f"FROM '{D}/bmunits.parquet'").drop_duplicates("bmUnit")
    psd = q(f"SELECT bmUnit, plant_name, latitude, longitude FROM '{GC}/psd_bmu_locations.parquet'")
    site = psd.dropna(subset=["latitude"]).drop_duplicates("plant_name").set_index("plant_name")
    manual = []
    for unit, plant, lat, lon in MANUAL:
        if lat is None:
            lat, lon = site.loc[plant, ["latitude", "longitude"]]
        manual.append({"bmUnit": unit, "plant_name": plant, "latitude": lat, "longitude": lon})
    manual = pd.DataFrame(manual)
    psd = pd.concat([psd[~psd["bmUnit"].isin(manual["bmUnit"])], manual], ignore_index=True)
    psd = psd.drop_duplicates("bmUnit")
    u = u.merge(psd, on="bmUnit", how="outer")
    u["fuel"] = u["fuelType"].map(FUEL_GROUPS).fillna("Other")
    # Batteries have fuel type OTHER or none; spot them by name or by unit ID (…B-1, …B-2)
    names = u["bmUnitName"].fillna("") + " " + u["plant_name"].fillna("")
    battery = (names.str.contains(r"BESS|Batter|Energy Storage", case=False)
               | u["bmUnit"].str.match(r"^[TE]_[A-Z0-9]+B-\d+$"))
    u.loc[u["fuel"].eq("Other") & battery, "fuel"] = "Battery"
    u["plant"] = u["plant_name"].replace(PLANT_NAMES).fillna(u["bmUnitName"]).fillna(u["bmUnit"])
    u["north"] = [north_of_b6(lo, la) for lo, la in zip(u["longitude"], u["latitude"])]
    u["located_by"] = u["north"].map(lambda n: None if n is None else "Coordinates")
    gsp = u["gspGroupId"].fillna("").str.strip()
    by_gsp = u["north"].isna() & gsp.ne("")
    u.loc[by_gsp, "north"] = gsp[by_gsp].isin(NORTH_GSP)
    u.loc[by_gsp, "located_by"] = "GSP group"
    u["region"] = u["north"].map({True: "North of B6", False: "South of B6"}).fillna("Not located")
    return u[["bmUnit", "plant", "fuel", "fuelType", "leadPartyName", "latitude", "longitude",
              "north", "region", "located_by", "gspGroupId"]]


def unit_periods(start=None, end=None):
    """Accepted bids and offers per unit and half-hour, with location and SO flag.

    so = True when any SO-flagged acceptance for the unit covers the half-hour.
    """
    df = q(f"""
        WITH t AS (
            SELECT bmUnit, settlementDate::DATE AS settlementDate, settlementPeriod, side,
                   min(startTime) AS startTime,
                   coalesce(sum(totalVolumeAccepted) FILTER (WHERE dataType = 'Original'), 0) AS orig,
                   coalesce(sum(totalVolumeAccepted) FILTER (WHERE dataType = 'Tagged'), 0) AS tagged
            FROM {_files('disptav', start, end)}
            GROUP BY ALL
        ), v AS (
            SELECT bmUnit, settlementDate, settlementPeriod, min(startTime) AS startTime,
                   -sum(CASE WHEN side = 'bid' THEN
                        CASE WHEN abs(orig) >= abs(tagged) THEN orig ELSE tagged END END) AS down_mwh,
                   sum(CASE WHEN side = 'offer' THEN
                        CASE WHEN abs(orig) >= abs(tagged) THEN orig ELSE tagged END END) AS up_mwh
            FROM t GROUP BY ALL
        ), c AS (
            SELECT bmUnit, settlementDate::DATE AS settlementDate, settlementPeriod,
                   sum(CASE WHEN side = 'bid' THEN totalCashflow END) AS bid_gbp,
                   sum(CASE WHEN side = 'offer' THEN totalCashflow END) AS offer_gbp
            FROM {_files('ebocf', start, end)}
            GROUP BY ALL
        ), so AS (
            SELECT DISTINCT bmUnit, settlementDate::DATE AS settlementDate, p AS settlementPeriod
            FROM {_files('boalf', start, end)},
                 range(settlementPeriodFrom, settlementPeriodTo + 1) r(p)
            WHERE soFlag
        )
        SELECT v.*, coalesce(c.bid_gbp, 0) AS bid_gbp, coalesce(c.offer_gbp, 0) AS offer_gbp,
               so.bmUnit IS NOT NULL AS so
        FROM v
        LEFT JOIN c USING (bmUnit, settlementDate, settlementPeriod)
        LEFT JOIN so USING (bmUnit, settlementDate, settlementPeriod)
        -- keep half-hours with money but no net volume too: accepted bids can net to zero
        -- MWh within a half-hour and still carry a cashflow (Peterhead, 7 Dec 2026: £0.13m)
        WHERE coalesce(v.down_mwh, 0) <> 0 OR coalesce(v.up_mwh, 0) <> 0
           OR coalesce(c.bid_gbp, 0) <> 0 OR coalesce(c.offer_gbp, 0) <> 0
    """)
    df[["down_mwh", "up_mwh"]] = df[["down_mwh", "up_mwh"]].fillna(0)
    df = df.merge(units(), on="bmUnit", how="left")
    df["region"] = df["region"].fillna("Not located")
    df["fuel"] = df["fuel"].fillna("Other")
    # who paid whom for the turn-down in this unit and half-hour (by the sign of the money,
    # so half-hours with a cashflow but no net volume count towards the £ totals)
    df["bid_direction"] = pd.Series(pd.NA, index=df.index, dtype="object")
    df.loc[df["bid_gbp"] < 0, "bid_direction"] = "Unit paid NESO"
    df.loc[df["bid_gbp"] > 0, "bid_direction"] = "NESO paid unit"
    df.loc[(df["down_mwh"] > 0) & (df["bid_gbp"] == 0), "bid_direction"] = "No payment"
    df["settlementDate"] = pd.to_datetime(df["settlementDate"])
    return df


def north_daily(up):
    """Turn-down north of B6 per day and fuel, with payment direction. `up` = unit_periods()."""
    n = up[(up["region"] == "North of B6") & ((up["down_mwh"] > 0) | (up["bid_gbp"] != 0))].copy()
    n["down_so_mwh"] = n["down_mwh"].where(n["so"], 0)
    for label, col in (("Unit paid NESO", "unit_paid"), ("NESO paid unit", "neso_paid")):
        mask = n["bid_direction"] == label
        n[f"{col}_mwh"] = n["down_mwh"].where(mask, 0)
        n[f"{col}_gbp"] = n["bid_gbp"].abs().where(mask, 0)
    cols = ["down_mwh", "down_so_mwh", "unit_paid_mwh", "unit_paid_gbp", "neso_paid_mwh", "neso_paid_gbp"]
    out = n.groupby(["settlementDate", "fuel"], as_index=False)[cols].sum()
    return out


def north_halfhourly(up):
    """Turn-down north of B6 per half-hour and fuel (MWh), wide by fuel."""
    n = up[(up["region"] == "North of B6") & (up["down_mwh"] > 0)]
    wide = (n.pivot_table(index=["settlementDate", "settlementPeriod", "startTime"], columns="fuel",
                          values="down_mwh", aggfunc="sum", fill_value=0)
              .reindex(columns=FUEL_ORDER, fill_value=0).reset_index())
    wide.columns.name = None
    return wide


def halfhourly_context(start=None, end=None):
    """Wind output, APX price and B6 day-ahead flow and limit per half-hour."""
    wind = q(f"""
        SELECT settlementDate::DATE AS settlementDate, settlementPeriod, sum(generation) AS wind_mw
        FROM {_files('fuelhh', start, end)} WHERE fuelType = 'WIND' GROUP BY ALL
    """)
    # MID's 'to' time includes the next day's first half-hour; keep each day's own periods.
    # N2EX reports zeros, so use APX.
    price = q(f"""
        SELECT DISTINCT settlementDate::DATE AS settlementDate, settlementPeriod, startTime,
               price AS apx_price, volume AS apx_volume
        FROM {_files('mid', start, end)} WHERE dataProvider = 'APXMIDP'
    """)
    out = wind.merge(price, on=["settlementDate", "settlementPeriod"], how="outer")
    b6 = b6_flows()
    # NESO's day-ahead times are UK clock time; Elexon's startTime is UTC
    out["local_time"] = (pd.to_datetime(out["startTime"]).dt.tz_localize("UTC")
                         .dt.tz_convert("Europe/London").dt.tz_localize(None))
    out = out.merge(b6, left_on="local_time", right_on="time", how="left").drop(columns="time")
    out["settlementDate"] = pd.to_datetime(out["settlementDate"])
    if start:
        out = out[out["settlementDate"] >= pd.Timestamp(start)]
    if end:
        out = out[out["settlementDate"] <= pd.Timestamp(end)]
    return out.sort_values(["settlementDate", "settlementPeriod"]).reset_index(drop=True)


def b6_flows():
    neso = D / "neso_day_ahead_constraint_flows_and_limits.parquet"
    if not neso.exists():  # fall back to the copy fetched for the grid constraints page
        neso = GC / "neso_day_ahead_constraint_flows_and_limits.parquet"
    b6 = q(f"""
        SELECT "Date_ Time GMT_BST" AS time, Limit_MW AS b6_limit_mw, Flow_MW AS b6_flow_mw
        FROM '{neso}'
        WHERE "Constraint Group" = '{B6_GROUP}' AND Limit_MW > 0 AND Limit_MW < 9999
          AND Flow_MW IS NOT NULL
    """)
    return b6.drop_duplicates("time")


def thermal_costs():
    neso = D / "neso_constraint_breakdown.parquet"
    if not neso.exists():
        neso = GC / "neso_constraint_breakdown.parquet"
    cb = q(f"""SELECT "Date"::DATE AS settlementDate, "Thermal constraints cost" AS thermal_gbp,
                      "Thermal constraints volume" AS thermal_mwh FROM '{neso}'""")
    cb["settlementDate"] = pd.to_datetime(cb["settlementDate"])
    return cb.drop_duplicates("settlementDate")


def context_daily(hh):
    """Daily wind, price, B6 and NESO thermal cost. `hh` = halfhourly_context()."""
    hh = hh.copy()
    hh["over_limit"] = (hh["b6_flow_mw"] > hh["b6_limit_mw"]).where(hh["b6_limit_mw"].notna())
    hh["b6_utilisation"] = hh["b6_flow_mw"] / hh["b6_limit_mw"]
    hh["px_x_vol"] = hh["apx_price"] * hh["apx_volume"]
    g = hh.groupby("settlementDate")
    out = pd.DataFrame({
        "wind_gwh": g["wind_mw"].sum() / 2 / 1000,
        "wind_mean_mw": g["wind_mw"].mean(),
        "apx_price": g["px_x_vol"].sum() / g["apx_volume"].sum(),
        "b6_share_over_limit": g["over_limit"].mean(),
        "b6_max_utilisation": g["b6_utilisation"].max(),
        "b6_limit_mw": g["b6_limit_mw"].median(),
    }).reset_index()
    return out.merge(thermal_costs(), on="settlementDate", how="left")


def winter_label(d):
    """'2025-26' for any date from 1 Nov 2025 to 31 Mar 2026."""
    d = pd.Timestamp(d)
    y = d.year if d.month >= 11 else d.year - 1
    return f"{y}-{str(y + 1)[2:]}"


def north_wide(nd, start, end):
    """One row per day: MWh turned down north of B6 by fuel, total, and which fuel led.

    leader: 'Gas > wind', 'Wind >= gas', 'Other fuels led' (neither gas nor wind turned
    down) or 'No turn-down'. Days missing from `nd` count as no turn-down.
    """
    w = (nd.pivot_table(index="settlementDate", columns="fuel", values="down_mwh",
                        aggfunc="sum", fill_value=0)
           .reindex(columns=FUEL_ORDER, fill_value=0)
           .reindex(pd.date_range(start, end, name="settlementDate"), fill_value=0))
    w.columns.name = None
    w["total"] = w[FUEL_ORDER].sum(axis=1)
    w["leader"] = "No turn-down"
    w.loc[w["total"] > 0, "leader"] = "Other fuels led"
    w.loc[(w["Gas"] > w["Wind"]) & (w["Gas"] > 0), "leader"] = "Gas > wind"
    w.loc[(w["Wind"] >= w["Gas"]) & (w["Wind"] > 0), "leader"] = "Wind >= gas"
    return w.reset_index()
