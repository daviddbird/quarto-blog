"""Prepare DNO licence area boundaries for mapping.

Source: NESO, "GIS Boundaries for GB DNO Licence Areas", 20240503 GeoJSON
(https://www.neso.energy/data-portal/gis-boundaries-gb-dno-license-areas),
NESO Open Data Licence. NESO notes the boundaries are approximate.

The file is in British National Grid (EPSG:27700). This converts it to
longitude/latitude for Plotly, thins the outlines (about 100 m tolerance),
and tags each licence area with its transmission owner's area:
SSEN North Scotland -> SHET, SPEN South and Central Scotland -> SPT,
everything else -> NGET (England and Wales).

Run from the repo root (after saving the GeoJSON in data/raw/grid-queue/):
    python -m src.grid_queue.boundaries

Output
    data/interim/grid_queue/dno_areas.geojson
"""
import json
from pathlib import Path

from pyproj import Transformer

RAW = Path("data/raw/grid-queue")
OUT = Path("data/interim/grid_queue")
TOLERANCE_M = 100

TO_AREA = {"North Scotland": "SHET", "South and Central Scotland": "SPT"}

_to_lonlat = Transformer.from_crs(27700, 4326, always_xy=True)


def _perp(p, a, b):
    (x, y), (x1, y1), (x2, y2) = p, a, b
    dx, dy = x2 - x1, y2 - y1
    if dx == dy == 0:
        return ((x - x1) ** 2 + (y - y1) ** 2) ** 0.5
    return abs(dy * x - dx * y + x2 * y1 - y2 * x1) / (dx * dx + dy * dy) ** 0.5


def simplify(pts, tol):
    """Ramer-Douglas-Peucker, iterative so long coastlines don't hit the recursion limit."""
    if len(pts) < 3:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        i, j = stack.pop()
        best, idx = 0.0, None
        for k in range(i + 1, j):
            d = _perp(pts[k], pts[i], pts[j])
            if d > best:
                best, idx = d, k
        if idx is not None and best > tol:
            keep[idx] = True
            stack += [(i, idx), (idx, j)]
    return [p for p, k in zip(pts, keep) if k]


def ring(coords):
    pts = simplify([tuple(c[:2]) for c in coords], TOLERANCE_M)
    if len(pts) < 4:
        return None
    lon, lat = _to_lonlat.transform([p[0] for p in pts], [p[1] for p in pts])
    return [[round(x, 4), round(y, 4)] for x, y in zip(lon, lat)]


def main() -> None:
    src = next(p for p in RAW.glob("*.geojson") if "dno" in p.name.lower())
    g = json.loads(src.read_text())
    feats = []
    for f in g["features"]:
        geom = f["geometry"]
        polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
        out = []
        for poly in polys:
            rings = [r for r in (ring(c) for c in poly) if r]
            if rings:
                out.append(rings)
        props = f["properties"]
        feats.append({
            "type": "Feature",
            "id": props["Name"].strip("_"),
            "properties": {"area": props["Area"], "dno": props["DNO"],
                           "host_to": TO_AREA.get(props["Area"], "NGET")},
            "geometry": {"type": "MultiPolygon", "coordinates": out},
        })
    OUT.mkdir(parents=True, exist_ok=True)
    dest = OUT / "dno_areas.geojson"
    dest.write_text(json.dumps({"type": "FeatureCollection", "features": feats}, separators=(",", ":")))
    print(f"{src.name} -> {dest} ({dest.stat().st_size / 1e3:,.0f} kB, {len(feats)} areas)")


if __name__ == "__main__":
    main()
