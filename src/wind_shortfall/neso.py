"""NESO's own record of wind turned down, as a check on the volumes taken from Elexon.

NESO publishes the bids it accepted on each wind unit in its incentive forecast ("Wind BOA
Volumes", MW per half-hour, negative), and that forecast unit by unit, which shows which
wind farms it covers. Licence: NESO Open Data Licence.

Run from the repo root (files already on disk are kept):
    python -m src.wind_shortfall.neso

Outputs, in data/raw/wind_shortfall/neso/
    boa_2025_26.csv, boa_2026_27.csv   accepted bids by wind unit and half-hour
    bmu_forecast.json                  the latest day-ahead forecast by wind unit
"""
import json

import duckdb
import pandas as pd

from src.b6_winter import fetch as B
from src.b6_winter import tidy as W

RAW = B.ROOT / "data" / "raw" / "wind_shortfall" / "neso"
API = "https://api.neso.energy"
BOA = API + "/dataset/102638b9-6214-4db6-9115-86b5e879d1ce/resource/{}/download/boa_data_{}.csv"
FILES = {
    "boa_2025_26.csv": BOA.format("7bf83942-3590-4fe5-9980-49a9546e30a9", "2025_26"),
    "boa_2026_27.csv": BOA.format("45598dcd-ea9c-4911-95f2-7946c5f3b034", "2026_27"),
    "bmu_forecast.json": API + "/api/3/action/datastore_search?resource_id=90e581e9-2d7f-4eaa-8fe0-6e323ee0f5f7&limit=32000",
}


def _elexon_names():
    """NESO's unit names to Elexon's."""
    rows = duckdb.sql(f"SELECT nationalGridBmUnit, elexonBmUnit FROM '{B.OUT}/bmunits.parquet'").fetchall()
    return dict(rows)


def bids(start, end, by="unit"):
    """Wind turned down over the dates given, GWh (positive), by unit or by Date.

    The files run April to March. A few units sometimes have two rows for a half-hour.
    They are parts of one total (together they match Elexon's figure), so they are summed.
    """
    y = pd.Timestamp(start).year - (pd.Timestamp(start).month < 4)
    d = pd.read_csv(RAW / f"boa_{y}_{(y + 1) % 100}.csv", parse_dates=["Date"])
    d = d[d["Date"].between(start, end)]
    assert not d.duplicated().any()      # the same row twice would be a real repeat
    d = d.assign(unit=d["Generator_Name"].map(_elexon_names()))
    assert d["unit"].notna().all()
    return d.groupby(by)["BOA_Volume"].sum() / -2000      # MW per half-hour to GWh


def forecast_units():
    """Elexon IDs of the wind units in NESO's latest day-ahead forecast."""
    records = json.loads((RAW / "bmu_forecast.json").read_text())["result"]["records"]
    names = _elexon_names()
    return {names[r["Generator_Name"]] for r in records}


def main():
    RAW.mkdir(parents=True, exist_ok=True)
    for name, url in FILES.items():
        path = RAW / name
        if path.exists() and path.stat().st_size > 10_000:
            continue
        body = B.get(url).content
        if len(body) < 10_000:
            raise SystemExit(f"{name}: got {len(body)} bytes, expected a data file")
        path.write_bytes(body)
        print(f"{name}: {len(body) / 1e6:.1f} MB")
    print(f"NESO's forecast covers {len(forecast_units())} wind units")
    for start, end in (("2026-11-24", "2026-11-27"), ("2025-11-01", "2026-03-31")):
        up = W.unit_periods(start, end)
        up = up[up["fuel"].eq("Wind")]
        ours = up.groupby(pd.to_datetime(up["settlementDate"]))["down_mwh"].sum() / 1000
        theirs = bids(start, end, by="Date")
        absent = [f"{d:%d %b %Y}" for d in ours.index.difference(theirs.index)]
        print(f"{start} to {end}: NESO {theirs.sum():,.1f} GWh, Elexon volumes {ours[theirs.index].sum():,.1f} GWh"
              + (f" (NESO's file has nothing for {', '.join(absent)}, left out of both)" if absent else ""))


if __name__ == "__main__":
    main()
