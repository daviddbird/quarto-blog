"""Fetch the historical weather series for the grid-2050 project, and tidy the UK parts.

Source: Bloomfield and Brayshaw (2021), ERA5 derived time series of European aggregated surface
weather variables, wind power, and solar power capacity factors: hourly data from 1950-2020.
University of Reading, https://doi.org/10.17864/1947.000321
Licence: CC BY 4.0. Credit the authors, link the licence and say what was changed.
They ask users to cite the paper as well: https://doi.org/10.5194/essd-14-2749-2022

Run from the repo root (the download is 1.8 GB; if it stops, run it again and it carries on):
    python -m src.grid_2050.fetch                 # download, then tidy
    python -m src.grid_2050.fetch --tidy-only     # tidy again without downloading

Outputs
    data/raw/grid_2050/ERA5_data_1950-2020.zip    as downloaded, never unpacked
    data/raw/grid_2050/README_ERA5.txt            the authors' notes
    data/interim/grid_2050/inventory.parquet      one row per file in the zip: shape, range, gaps
    data/interim/grid_2050/weather_uk.parquet     one row per hour, UK totals
    data/interim/grid_2050/solar_regions.parquet          one row per hour, 12 UK regions
    data/interim/grid_2050/wind_onshore_regions.parquet   one row per hour, 12 UK regions
    data/interim/grid_2050/wind_offshore_zones.parquet    one row per hour, 17 shipping zones

Wind and solar are capacity factors from 0 to 1. Times are UTC. Nothing is filled in or adjusted.
Each solar value covers the hour ending at its label (June sun centres on 12.7 UTC, not 12.2), so shift
it when joining to demand labelled by the start of the hour. The Fisher shipping zone is zero throughout.
Temperatures are population-weighted, in Celsius: temp_recorded is ERA5 as it was, and temp_level_1950
(1980, 2010, 2020) has the warming trend removed and every year set to that year's level of warming.
"""
import argparse
import io
import time
import zipfile
from pathlib import Path

import duckdb
import h5py
import numpy as np
import pandas as pd
import requests

BASE = "https://researchdata.reading.ac.uk/321"
ZIP_URL = f"{BASE}/4/ERA5_data_1950-2020.zip"
README_URL = f"{BASE}/3/README_ERA5.txt"

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw" / "grid_2050"
OUT = ROOT / "data" / "interim" / "grid_2050"
ZIP_PATH = RAW / "ERA5_data_1950-2020.zip"

TIME = "time_in_hours_from_first_jan_1950"

# The authors' README swaps "onshore" and "offshore" when describing the NUTS_0 wind files.
# The folder and file names are used here; the notebook checks them against the data.
# sim_0 = wind farms operating in April 2021; sim_1 = those plus proposed farms.
UK_WIND = {
    "wind_onshore_2021": "wp_onshore/NUTS_0_wp_ons_sim_0_historical_loc_weighted.nc",
    "wind_onshore_proposed": "wp_onshore/NUTS_0_wp_ons_sim_1_historical_loc_weighted.nc",
    "wind_offshore_2021": "wp_offshore/NUTS_0_wp_ofs_sim_0_historical_loc_weighted.nc",
    "wind_offshore_proposed": "wp_offshore/NUTS_0_wp_ofs_sim_1_historical_loc_weighted.nc",
}
# The version weighted by solar farm location is empty in the published zip, so this is a plain
# average over the UK's land area. Use solar_regions.parquet to weight it by capacity.
UK_SOLAR = "solar_power_capacity_factor/NUTS_0_sp_historical.nc"
UK_TEMP = "t2m/NUTS_0_t2m_detrended_timeseries_historical_pop_weighted.nc"
REGIONAL = {
    "solar_regions": "solar_power_capacity_factor/NUTS_1_sp_historical.nc",
    "wind_onshore_regions": "wp_onshore/NUTS_1_wp_historical.nc",
    "wind_offshore_zones": "wp_offshore/Shipping_zones_United_Kingdom_wp_ofs_historical.nc",
}

session = requests.Session()
session.headers["User-Agent"] = "davidbird.org grid-2050 analysis"


# ---------- download ----------

def download():
    RAW.mkdir(parents=True, exist_ok=True)
    r = session.get(README_URL, timeout=60)
    r.raise_for_status()
    (RAW / "README_ERA5.txt").write_bytes(r.content)

    if ZIP_PATH.exists():
        print(f"Already downloaded: {ZIP_PATH.name} ({ZIP_PATH.stat().st_size / 1e9:.2f} GB)")
        return
    r = session.head(ZIP_URL, timeout=60, allow_redirects=True)
    r.raise_for_status()
    size = int(r.headers["Content-Length"])
    part = ZIP_PATH.with_name(ZIP_PATH.name + ".part")
    print(f"Downloading {size / 1e9:.2f} GB...")
    failures = 0
    while True:
        have = part.stat().st_size if part.exists() else 0
        if have >= size:
            break
        try:
            append(part, have, size)
        except requests.RequestException as e:
            now = part.stat().st_size if part.exists() else 0
            failures = 1 if now > have else failures + 1    # start counting again after progress
            if failures > 4:
                raise
            print(f"  retry in {5 * failures}s after: {e}")
            time.sleep(5 * failures)
    if part.stat().st_size != size:
        raise RuntimeError(f"{part.name} is {part.stat().st_size:,} bytes, expected {size:,}. Delete it and rerun.")
    part.rename(ZIP_PATH)
    print(f"  saved {ZIP_PATH.name}")


def append(part, have, size):
    """Download from byte `have` onwards, adding to the partial file."""
    with session.get(ZIP_URL, headers={"Range": f"bytes={have}-"} if have else {}, stream=True, timeout=120) as r:
        r.raise_for_status()
        resumed = r.status_code == 206
        done = have if resumed else 0
        shown = done
        with open(part, "ab" if resumed else "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
                done += len(chunk)
                if done - shown >= 100e6 or done == size:
                    print(f"  {done / 1e6:,.0f} of {size / 1e6:,.0f} MB")
                    shown = done
    if done < size:
        raise requests.ConnectionError(f"connection closed at {done / 1e6:,.0f} MB")


# ---------- read ----------

def text(values):
    return [v.decode() if isinstance(v, bytes) else str(v) for v in np.asarray(values).ravel()]


def open_nc(z, name):
    """Open one netCDF-4 file from the zip. Reading it all also tests its checksum."""
    return h5py.File(io.BytesIO(z.read(name)), "r")


def data_name(nc):
    """The main variable is the numeric one with the most dimensions."""
    found = [k for k, v in nc.items() if isinstance(v, h5py.Dataset) and v.ndim >= 2 and v.dtype.kind == "f"]
    return found[0] if len(found) == 1 else None


def describe(name, info, nc):
    row = {"file": name.split("/", 1)[1], "mb": info.file_size / 1e6, "variables": ", ".join(nc.keys()),
           "shape": "", "regions": "", "missing": None, "min": None, "max": None, "note": ""}
    var = data_name(nc)
    if var is None:
        row["note"] = "EMPTY: no data" if len(nc) == 0 else "CHECK: no single main variable"
        return row
    d = nc[var][...]
    bad = ~np.isfinite(d)
    row.update(shape=" x ".join(f"{n:,}" for n in d.shape), missing=int(bad.sum()))
    if "NUTS_keys" in nc:
        row["regions"] = ", ".join(text(nc["NUTS_keys"][...]))
    if not bad.all():
        row.update(min=float(np.nanmin(d)), max=float(np.nanmax(d)))
    return row


def hours(nc):
    t = nc[TIME][...].astype("float64")
    if not np.array_equal(t, np.round(t)):
        raise ValueError("time is not in whole hours")
    return pd.Timestamp("1950-01-01") + pd.to_timedelta(t.astype("int64"), unit="h")


def by_region(nc):
    """Region x time array and the region names, whichever way round the file is."""
    names, d, n = text(nc["NUTS_keys"][...]), nc[data_name(nc)], nc[TIME].shape[0]
    if d.shape == (len(names), n):
        return names, d[...]
    if d.shape == (n, len(names)):
        return names, d[...].T
    raise ValueError(f"unexpected shape {d.shape} for {len(names)} regions and {n:,} hours")


def uk_temperature(nc):
    """The UK's population-weighted temperature: as recorded, and at fixed levels of warming."""
    names, levels, n = text(nc["NUTS_keys"][...]), text(nc["trend_levels"][...]), nc[TIME].shape[0]
    d = nc[data_name(nc)]
    want = {"level": len(levels), "region": len(names), "time": n}
    if len(set(want.values())) != 3 or sorted(d.shape) != sorted(want.values()):
        raise ValueError(f"unexpected temperature shape {d.shape}, wanted {want}")
    axis = {k: d.shape.index(v) for k, v in want.items()}
    print(f"  temperature levels in the file: {levels}")
    out = {}
    for i, level in enumerate(levels):
        pick = [slice(None)] * 3
        pick[axis["level"]], pick[axis["region"]] = i, names.index("UK")
        year = int(float(level))    # "1950.0" and so on; "0.0" is the series with no trend removed
        out["temp_recorded" if year == 0 else f"temp_level_{year}"] = d[tuple(pick)]
    if len(out) != len(levels) or "temp_recorded" not in out:
        raise ValueError(f"unexpected temperature levels: {levels}")
    return dict(sorted(out.items(), key=lambda kv: (kv[0] != "temp_recorded", kv[0])))


# ---------- tidy ----------

def save(df, name):
    path = OUT / f"{name}.parquet"
    con = duckdb.connect()
    con.register("df", df)
    con.execute(f"COPY (SELECT * FROM df) TO '{path.as_posix()}' (FORMAT parquet)")
    print(f"  {name:<22} {len(df):>8,} rows  {len(df.columns):>2} columns")


def tidy():
    OUT.mkdir(parents=True, exist_ok=True)
    wanted = {**{f: ("uk", c) for c, f in UK_WIND.items()}, UK_SOLAR: ("uk", "solar_area_average"),
              UK_TEMP: ("temp", None), **{f: ("regional", c) for c, f in REGIONAL.items()}}
    rows, uk, regional, clock = [], {}, {}, None
    with zipfile.ZipFile(ZIP_PATH) as z:
        files = [i for i in z.infolist() if i.filename.endswith(".nc") and not i.filename.startswith("__MACOSX")]
        print(f"Reading {len(files)} files (a minute or two)...")
        for info in files:
            short = info.filename.split("/", 1)[1]
            with open_nc(z, info.filename) as nc:
                rows.append(describe(info.filename, info, nc))
                kind, column = wanted.pop(short, (None, None))
                if kind is None:
                    continue
                t = hours(nc)
                if clock is None:
                    clock = t
                elif not clock.equals(t):
                    raise ValueError(f"{short}: hours differ from the other files")
                if kind == "temp":
                    uk.update(uk_temperature(nc))
                else:
                    names, d = by_region(nc)
                    if kind == "uk":
                        uk[column] = d[names.index("UK")]
                    else:
                        regional[column] = pd.DataFrame(d.T, columns=names)
    if wanted:
        raise RuntimeError(f"not found in the zip: {sorted(wanted)}")

    inventory = pd.DataFrame(rows)
    for col in ["missing", "min", "max"]:
        inventory[col] = pd.to_numeric(inventory[col])
    for note, file in inventory.loc[inventory["note"] != "", ["note", "file"]].itertuples(index=False):
        print(f"  {note}: {file}")
    print("Saving...")
    save(inventory, "inventory")
    order = list(UK_WIND) + ["solar_area_average"] + [c for c in uk if c.startswith("temp_")]
    save(pd.DataFrame({"time_utc": clock, **{c: uk[c] for c in order}}), "weather_uk")
    for name, df in regional.items():
        df.insert(0, "time_utc", clock)
        save(df, name)
    print(f"Hours covered: {clock.min():%Y-%m-%d %H:%M} to {clock.max():%Y-%m-%d %H:%M}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--tidy-only", action="store_true", help="use the zip already downloaded")
    if not p.parse_args().tidy_only:
        download()
    tidy()


if __name__ == "__main__":
    main()
