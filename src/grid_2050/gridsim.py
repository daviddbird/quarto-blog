"""Fetch the settings and data behind Run the Grid's "2050 plan", and check our model against them.

Source: Run the Grid, https://runthegrid.co.uk, by Richard Lyon, powered by Grid Sim. The site runs Grid Sim
in the browser and downloads one data file, which holds the settings of each preset and the half-hourly
demand, wind and solar for 1985 to 2024. This saves that file and unpacks it.
Licence, from the file itself: data CC BY 4.0, code MIT or Apache-2.0. The file lists the credits it
needs, saved in gridsim_settings.json: they belong on the page.

Run from the repo root (17 MB, one request):
    python -m src.grid_2050.gridsim                 # download, unpack, then check the model
    python -m src.grid_2050.gridsim --tidy-only     # the same without downloading

Outputs
    data/raw/grid_2050/gridsim-traces.bin.gz             as downloaded
    data/interim/grid_2050/gridsim_settings.json         settings, credits and version
    data/interim/grid_2050/gridsim_half_hourly.parquet   time_utc, 2050 demand (GW), wind and solar capacity factors

demand_gw is before flexible demand moves anything, and leaves out electrolysis.
"""
import argparse
import gzip
import json

import duckdb
import numpy as np
import pandas as pd

from src.grid_2050.fetch import OUT, RAW, save, session
from src.grid_2050.model import Settings, Store, hours_short, run

URL = "https://runthegrid.co.uk/data/gridsim-traces.bin.gz"
FILE = RAW / "gridsim-traces.bin.gz"
MAGIC = b"GRIDSIM1"
PRESET = "plan2050"

# What Run the Grid showed on 26 December 2026, engine 0.2.0 (af7729fd7671): hours a year with demand unmet
PUBLISHED = {"surplus": 312.3625, "top_up": 264.95}
PUBLISHED_YEARS = {1987: 919.5, 2010: 773.0, 2012: 401.5}


def download():
    if FILE.exists():
        print(f"Already downloaded: {FILE.name}")
        return
    RAW.mkdir(parents=True, exist_ok=True)
    r = session.get(URL, timeout=300)
    r.raise_for_status()
    FILE.write_bytes(r.content)
    print(f"  saved {FILE.name} ({len(r.content) / 1e6:.1f} MB)")


def unpack():
    """The file is: 8 bytes GRIDSIM1, the header's length, a JSON header, then one block of numbers per array."""
    raw = FILE.read_bytes()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    if raw[:8] != MAGIC:
        raise ValueError(f"not a Grid Sim data file: starts {raw[:8]!r}")
    size = int.from_bytes(raw[8:12], "little")
    head = json.loads(raw[12:12 + size])
    n, names = head["periods"], head["arrays"]
    if head["value_type"] != "f32" or len(raw) != 12 + size + 4 * n * len(names):
        raise ValueError("the file's layout has changed: check it before going on")
    values = np.frombuffer(raw, dtype="<f4", offset=12 + size).reshape(len(names), n)
    return head, dict(zip(names, values))


def tidy():
    OUT.mkdir(parents=True, exist_ok=True)
    head, arrays = unpack()
    keep = {k: head[k] for k in ("engine", "start", "end", "step_minutes", "credits", "licence", "presets")}
    keep["traces"] = head["trace_sets"][PRESET]
    (OUT / "gridsim_settings.json").write_text(json.dumps(keep, indent=1))
    print(f"Engine {head['engine']}; {head['start']} to {head['end']}")
    d = pd.DataFrame({"time_utc": pd.date_range(head["start"][:10], periods=head["periods"], freq=f"{head['step_minutes']}min"),
                      "demand_gw": arrays[f"{PRESET}.demand_gw"],
                      "wind_offshore": arrays[f"{PRESET}.offshore_wind_cf"],
                      "wind_onshore": arrays[f"{PRESET}.onshore_wind_cf"],
                      "solar": arrays[f"{PRESET}.solar_cf"]})
    save(d, "gridsim_half_hourly")


def load():
    d = duckdb.sql(f"SELECT * FROM '{(OUT / 'gridsim_half_hourly.parquet').as_posix()}' ORDER BY time_utc").df()
    return d.set_index("time_utc"), json.loads((OUT / "gridsim_settings.json").read_text())


def settings(preset, storage_rule="surplus"):
    """Our model's version of a Grid Sim preset."""
    p = preset["settings"]
    firm = [x["capacity_gw"] * x["availability"] for x in p["plant"]]
    must = sum(f * x.get("minimum_output", 0) for f, x in zip(firm, p["plant"]))
    cables, move = p.get("cables") or {}, p.get("flexible_demand") or {}
    return Settings(
        must_run=must, plant=sum(firm) - must,
        imports=cables.get("capacity_gw", 0) * (cables.get("share_in_a_shortage") or 0),
        stores=[Store(x["kind"], x["power_gw"], x["energy_gwh"], x["round_trip_efficiency"])
                for x in sorted(p["stores"], key=lambda x: x["dispatch_order"])],
        flexible=move.get("cap_gw", 0), flexible_hours=move.get("window_half_hours", 96) // 2,
        storage_rule=storage_rule)


def renewables(d, preset):
    p = preset["settings"]
    # the stored numbers have 7 digits: use full precision for the sums
    x = d.astype("float64")
    return (p["offshore_wind_gw"] * x["wind_offshore"] + p["onshore_wind_gw"] * x["wind_onshore"] + p["solar_gw"] * x["solar"]).values


def check():
    """Our model with Grid Sim's settings and data should give Grid Sim's answer."""
    d, info = load()
    preset, years = info["presets"][PRESET], d.index.year
    supply, good = renewables(d, preset), True
    print("Our model against Grid Sim, hours a year with demand unmet:")
    for rule, want in PUBLISHED.items():
        unmet = run(d["demand_gw"].values, supply, settings(preset, rule))
        got = hours_short(unmet) / years.nunique()
        good &= abs(got - want) < 0.05
        print(f"  {rule:<8} ours {got:9.4f}   theirs {want:9.4f}")
        if rule == "surplus":
            for y, want_year in PUBLISHED_YEARS.items():
                ours = hours_short(unmet[years == y])
                good &= abs(ours - want_year) <= 1
                print(f"    {y}   ours {ours:9.1f}   theirs {want_year:9.1f}")
    print("PASS" if good else "CHECK: these should match. Has the site's data changed?")


def one_change():
    """Change one of Grid Sim's settings at a time: hours a year short, 40-year average, and in the three shared years."""
    d, info = load()
    preset, years = info["presets"][PRESET], d.index.year
    supply, demand = renewables(d, preset), d["demand_gw"].values

    def plant(available, everything=False):
        p = json.loads(json.dumps(preset))
        for x in p["settings"]["plant"]:
            x["availability"] = 1.0 if everything else available.get(x["technology"], x["availability"])
        return settings(p)

    base, cables = settings(preset), preset["settings"]["cables"]["capacity_gw"]
    firm = {"nuclear": 0.95, "beccs": 0.95}
    cases = {
        "As published": (base, demand),
        "Cables deliver all 27.9 GW in a shortage": (base.but(imports=cables), demand),
        "No cables": (base.but(imports=0.0), demand),
        "All plant always available": (plant({}, everything=True), demand),
        "Demand 10% lower in every half-hour": (base, demand * 0.9),
        "Nuclear and biomass with carbon capture 95% available": (plant(firm), demand),
        "Low-carbon backup 94% available": (plant({"low_carbon_dispatchable": 0.94}), demand),
        "Storage topped up from spare plant": (base.but(storage_rule="top_up"), demand),
        "No flexible demand": (base.but(flexible=0.0), demand),
        "Cables at 100%, nuclear and all biomass and other plant at 95%, backup at 94%, storage topped up": (
            plant({**firm, "other_generation": 0.95, "low_carbon_dispatchable": 0.94}).but(imports=cables, storage_rule="top_up"), demand)}
    rows = {}
    for name, (s, use) in cases.items():
        unmet = run(use, supply, s)
        rows[name] = {"average": hours_short(unmet) / years.nunique(), **{y: hours_short(unmet[years == y]) for y in PUBLISHED_YEARS}}
    return pd.DataFrame(rows).T


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--tidy-only", action="store_true", help="use the file already downloaded")
    if not p.parse_args().tidy_only:
        download()
    tidy()
    check()


if __name__ == "__main__":
    main()
