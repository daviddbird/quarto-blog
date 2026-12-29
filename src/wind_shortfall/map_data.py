"""Data for the map in the wind shortfall animation.

1. Hourly wind speed and direction at 100 m on a 0.5 degree grid over Britain, from the
   Open-Meteo Historical Weather API (ERA5 reanalysis). No API key; free for
   non-commercial use; CC BY 4.0, attribution required.
   ERA5: "Generated using Copernicus Climate Change Service information 2026."
2. Wind switched off by wind farm and hour, from the accepted bids already on disk.

Run from the repo root, after src.wind_shortfall.fetch:
    python -m src.wind_shortfall.map_data

Open-Meteo counts each location as a call (limit 600 a minute), so the grid goes in
batches with pauses: about two and a half minutes. Batches on disk are skipped on re-runs.

Outputs
    data/raw/wind_shortfall/wind_grid_<n>.json
    data/interim/wind_shortfall/wind_grid.parquet    hour, lat, lon, speed (m/s), direction (from, degrees)
    data/interim/wind_shortfall/farm_hourly.parquet  hour, plant, lat, lon, mw switched off
"""
import json
import time

import duckdb
import pandas as pd

from src.b6_winter import fetch as B
from src.b6_winter import tidy as W

RAW = B.ROOT / "data" / "raw" / "wind_shortfall"
OUT = B.ROOT / "data" / "interim" / "wind_shortfall"
URL = "https://archive-api.open-meteo.com/v1/archive"
START, END = "2026-11-24", "2026-11-27"
LATS = [49 + i / 2 for i in range(27)]     # 49 to 62 N
LONS = [-12 + i / 2 for i in range(35)]    # 12 W to 5 E
BATCH, PAUSE = 100, 14

# Wind farms with no coordinates in the shared table. Approximate, for drawing only.
PLACED = {
    "T_LIMKW-1": ("Limekiln", 58.52, -3.75),             # near Reay, Caithness
    "E_CMSTW-2": ("Camster II", 58.41, -3.28),           # Caithness
    "T_BENBW-1": ("Benbrack", 55.25, -4.15),             # Dumfries and Galloway
    "T_GLNKW-1": ("Glen Kyllachy", 57.33, -4.02),        # south of Inverness
}


def fetch_grid():
    RAW.mkdir(parents=True, exist_ok=True)
    pts = [(a, o) for a in LATS for o in LONS]
    batches = [pts[i:i + BATCH] for i in range(0, len(pts), BATCH)]
    frames = []
    for n, b in enumerate(batches):
        path = RAW / f"wind_grid_{n}.json"
        if not path.exists():
            data = B.get(URL, {
                "latitude": ",".join(str(p[0]) for p in b), "longitude": ",".join(str(p[1]) for p in b),
                "start_date": START, "end_date": END, "hourly": "wind_speed_100m,wind_direction_100m",
                "wind_speed_unit": "ms", "timezone": "GMT", "models": "era5"}).json()
            if len(data) != len(b):
                raise SystemExit(f"batch {n}: asked for {len(b)} points, got {len(data)}")
            path.write_text(json.dumps(data))
            print(f"  batch {n + 1} of {len(batches)}")
            if n < len(batches) - 1:
                time.sleep(PAUSE)
        for (lat, lon), d in zip(b, json.loads(path.read_text())):
            h = d["hourly"]
            frames.append(pd.DataFrame({"hour": pd.to_datetime(h["time"]), "lat": lat, "lon": lon,
                                        "speed": h["wind_speed_100m"], "direction": h["wind_direction_100m"]}))
    return pd.concat(frames, ignore_index=True)


def farm_hourly():
    up = W.unit_periods(START, END)
    f = up[(up["fuel"] == "Wind") & (up["down_mwh"] > 0)].copy()
    for unit, (name, lat, lon) in PLACED.items():
        f.loc[f["bmUnit"] == unit, ["plant", "latitude", "longitude"]] = [name, lat, lon]
    f["hour"] = pd.to_datetime(f["startTime"]).dt.floor("h")
    # MWh over the hour is the average MW
    return (f.groupby(["hour", "plant", "latitude", "longitude"], dropna=False)["down_mwh"].sum()
             .reset_index().rename(columns={"latitude": "lat", "longitude": "lon", "down_mwh": "mw"}))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    farms = farm_hourly()
    duckdb.sql(f"COPY (SELECT * FROM farms) TO '{OUT / 'farm_hourly.parquet'}' (FORMAT parquet)")
    print(f"Farms: {farms['plant'].nunique()}, {farms['mw'].sum() / 1000:.1f} GWh switched off, "
          f"{farms.loc[farms['lat'].isna(), 'mw'].sum() / 1000:.1f} GWh with no location")
    grid = fetch_grid()
    duckdb.sql(f"COPY (SELECT * FROM grid) TO '{OUT / 'wind_grid.parquet'}' (FORMAT parquet)")
    print(f"Wind grid: {len(grid):,} rows (expect {len(LATS) * len(LONS) * 96:,}), "
          f"{int(grid['speed'].isna().sum())} missing, speeds {grid['speed'].min():.1f} to {grid['speed'].max():.1f} m/s")


if __name__ == "__main__":
    main()
