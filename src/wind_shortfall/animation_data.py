"""Build the data file for the wind shortfall animation.

Joins the hourly totals (split.py), the wind grid and wind farm hours (map_data.py) and a
coastline into one small JSON file that sits beside the page.

Coastline: Natural Earth 1:10m, public domain, via the world-atlas package, in coast.json.

Run from the repo root, after fetch.py, map_data.py and split.py:
    python -m src.wind_shortfall.animation_data
"""
import json
from pathlib import Path

import duckdb
import numpy as np

from src.wind_shortfall import split as S

PAGE = S.W.ROOT / "projects" / "wind-shortfall"


def main():
    h = duckdb.sql(f"SELECT windfor_mw f, metered_mw m, curtailed_mw c FROM '{S.OUT}/split_hourly.parquet' ORDER BY hour").df()
    assert len(h) == 96 and not h.isna().any().any()

    g = duckdb.sql(f"SELECT * FROM '{S.OUT}/wind_grid.parquet' WHERE lon BETWEEN -10 AND 4.5 "
                   f"AND lat BETWEEN 49.5 AND 61.5 ORDER BY hour, lat, lon").df()
    way = np.radians(g["direction"])           # the direction the wind blows from
    g["u"], g["v"] = (-g["speed"] * np.sin(way)).round(1), (-g["speed"] * np.cos(way)).round(1)
    lats, lons, hours = (sorted(g[k].unique().tolist()) for k in ("lat", "lon", "hour"))
    assert len(g) == len(lats) * len(lons) * 96

    farms = []
    fh = duckdb.sql(f"SELECT * FROM '{S.OUT}/farm_hourly.parquet'").df()
    index = sorted(g["hour"].unique())
    for (plant, lat, lon), x in fh.groupby(["plant", "lat", "lon"]):
        mw = x.set_index("hour")["mw"].reindex(index, fill_value=0)
        farms.append({"plant": plant, "lat": round(lat, 3), "lon": round(lon, 3), "mw": [round(v) for v in mw], "avg": round(mw.mean(), 1)})
    farms.sort(key=lambda f: -f["avg"])
    assert abs(sum(f["avg"] for f in farms) - h["c"].mean()) < 2

    data = {"D": h.round(0).astype(int).to_dict("records"),
            "G": {"lats": lats, "lons": lons, "u": g["u"].values.reshape(96, -1).tolist(), "v": g["v"].values.reshape(96, -1).tolist()},
            "F": farms, "LAND": json.loads((Path(__file__).parent / "coast.json").read_text())}
    PAGE.mkdir(parents=True, exist_ok=True)
    out = PAGE / "animation-data.json"
    out.write_text(json.dumps(data, separators=(",", ":")))
    print(f"wrote {out.relative_to(S.W.ROOT)} ({out.stat().st_size / 1e6:.2f} MB, {len(farms)} wind farms)")


if __name__ == "__main__":
    main()
