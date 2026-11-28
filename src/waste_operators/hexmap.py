"""Hexagonal maps of waste received at permitted sites in England, by waste type.

Two versions:
  small_multiples()  static panels, one per waste type (matplotlib, no extra installs)
  interactive_map()  one map with a waste-type dropdown (plotly + h3 + pyproj)

Both aggregate site locations into hexagons, so no individual site or operator is
named. The maps show where waste is RECEIVED (throughput at sites), not where it arises.

Use from a notebook or a Quarto page (repo root as working directory):
    import sys; sys.path.append("src")
    from waste_operators.hexmap import site_waste, check_coordinates, small_multiples
    df = site_waste("ewc_chapter")
    check_coordinates(df)
    small_multiples(df)
"""
import textwrap

import numpy as np
import pandas as pd

PARQUET = "data/interim/waste_received_2025.parquet"
SOURCE_NOTE = (
    "Tonnes received at permitted waste sites in England, 2025 (excluding EWC chapter 19 and mobile plants). "
    "Source: Environment Agency, 2025 Waste Data Interrogator. © Environment Agency copyright."
)
MAP_NOTE = "Source: Environment Agency, 2025 Waste Data Interrogator. © Environment Agency copyright."


def site_waste(category="ewc_chapter", exclude_chapter_19=True, exclude_mobile_plants=True,
               exclude_epr=(), parquet=PARQUET) -> pd.DataFrame:
    """Tonnes received per site location (easting, northing) and waste category.

    category: any column in the parquet, e.g. 'ewc_chapter' or 'soc_sub_category'.
    Mobile plants are excluded by default: they have no fixed site, and many share a
    placeholder location (easting 80341, northing 5767) in the sea off Cornwall.
    exclude_epr: permit numbers to leave off the map, e.g. sites whose postcode and grid
    reference disagree. Keep the list in the notebook or page and say why on the page.
    """
    import duckdb

    where = "easting > 0 AND northing > 0"
    if exclude_chapter_19:
        where += " AND ewc_chapter NOT LIKE '19%'"
    if exclude_mobile_plants:
        where += " AND facility_type NOT LIKE 'Mobile Plant%'"
    if exclude_epr:
        quoted = ", ".join("'" + str(e).replace("'", "''") + "'" for e in exclude_epr)
        where += f" AND epr_number NOT IN ({quoted})"
    sql = f"""
        SELECT easting, northing, {category} AS category, SUM(tonnes_received) AS tonnes
        FROM '{parquet}'
        WHERE {where}
        GROUP BY ALL
    """
    return duckdb.sql(sql).df()


def mobile_plant_summary(exclude_chapter_19=True, parquet=PARQUET) -> pd.DataFrame:
    """Permits and tonnes received by mobile plants (left off the maps; report these separately)."""
    import duckdb

    where = "facility_type LIKE 'Mobile Plant%'"
    if exclude_chapter_19:
        where += " AND ewc_chapter NOT LIKE '19%'"
    return duckdb.sql(f"""
        SELECT facility_type, COUNT(DISTINCT epr_number) AS permits,
               ROUND(SUM(tonnes_received)) AS tonnes
        FROM '{parquet}' WHERE {where} GROUP BY 1 ORDER BY 3 DESC
    """).df()


def check_coordinates(df: pd.DataFrame) -> None:
    """Print a quick sanity check on the British National Grid coordinates."""
    ok = df["easting"].between(80_000, 700_000) & df["northing"].between(0, 700_000)
    print(f"rows: {len(df):,}   outside the plausible range for England: {(~ok).sum():,}")
    print(f"tonnes outside range: {df.loc[~ok, 'tonnes'].sum():,.0f} of {df['tonnes'].sum():,.0f}")
    print("Also plot df.plot.scatter('easting', 'northing', s=1): you should see England, "
          "not a mirror image (swapped coordinates).")


def small_multiples(df, top_n=8, ncols=4, gridsize=45, figsize=(16, 9)):
    """Static hexagon maps, one panel per waste type (the top_n by tonnage)."""
    import matplotlib.pyplot as plt
    from matplotlib.colors import LogNorm

    df = df[df["easting"].between(80_000, 700_000) & df["northing"].between(0, 700_000)]
    totals = df.groupby("category")["tonnes"].sum().nlargest(top_n)
    cats = list(totals.index)
    nrows = int(np.ceil(len(cats) / ncols))
    extent = (df["easting"].min(), df["easting"].max(), df["northing"].min(), df["northing"].max())

    fig, axes = plt.subplots(nrows, ncols, figsize=figsize, squeeze=False)
    for ax in axes.ravel():
        ax.axis("off")
    for ax, cat in zip(axes.ravel(), cats):
        d = df[df["category"] == cat]
        hb = ax.hexbin(
            d["easting"], d["northing"], C=d["tonnes"], reduce_C_function=np.sum,
            gridsize=gridsize, extent=extent, mincnt=1, norm=LogNorm(),
            cmap="YlOrRd", linewidths=0.2, edgecolors="white",
        )
        ax.set_aspect("equal")
        ax.set_title(f"{textwrap.fill(cat.title(), 38)}\n{totals[cat] / 1e6:,.1f}M tonnes", fontsize=9)
        cb = fig.colorbar(hb, ax=ax, shrink=0.6, pad=0.01)
        cb.ax.tick_params(labelsize=7)
    fig.text(0.01, 0.005, SOURCE_NOTE, fontsize=7, color="grey")
    fig.tight_layout(rect=(0, 0.02, 1, 1))
    return fig


# ---------------------------------------------------------------------------
# Interactive version: pip install plotly h3 pyproj nbformat
# Needs plotly >= 5.24 (uses Choroplethmap). Basemap tiles load from CARTO at view time.
# ---------------------------------------------------------------------------
def hex_table(df, resolution=5) -> pd.DataFrame:
    """Aggregate site locations into H3 hexagons (resolution 5: each hexagon covers roughly 250 square km)."""
    import h3
    from pyproj import Transformer

    df = df[df["easting"].between(80_000, 700_000) & df["northing"].between(0, 700_000)].copy()
    to_wgs84 = Transformer.from_crs(27700, 4326, always_xy=True)
    df["lon"], df["lat"] = to_wgs84.transform(df["easting"].to_numpy(), df["northing"].to_numpy())
    df["hex"] = [h3.latlng_to_cell(la, lo, resolution) for la, lo in zip(df["lat"], df["lon"])]
    return df.groupby(["category", "hex"], as_index=False).agg(
        tonnes=("tonnes", "sum"), sites=("tonnes", "size")
    )


def _geojson(hexes):
    import h3

    features = []
    for h in hexes:
        ring = [[lng, lat] for lat, lng in h3.cell_to_boundary(h)]
        ring.append(ring[0])
        features.append({"type": "Feature", "id": h, "properties": {},
                         "geometry": {"type": "Polygon", "coordinates": [ring]}})
    return {"type": "FeatureCollection", "features": features}


def interactive_map(df, top_n=8, resolution=5):
    """One map with a dropdown to switch waste type. Colour is log10 of tonnes received."""
    import plotly.graph_objects as go

    table = hex_table(df, resolution)
    cats = list(table.groupby("category")["tonnes"].sum().nlargest(top_n).index)

    fig = go.Figure()
    for i, cat in enumerate(cats):
        t = table[table["category"] == cat]
        z = np.log10(t["tonnes"].clip(lower=1))
        ticks = list(range(int(np.ceil(z.min())), int(np.floor(z.max())) + 1))
        fig.add_trace(go.Choroplethmap(
            geojson=_geojson(t["hex"]), locations=t["hex"], z=z,
            customdata=np.c_[t["tonnes"].round(0), t["sites"]],
            hovertemplate="%{customdata[0]:,.0f} tonnes received<br>"
                          "%{customdata[1]} site locations<extra></extra>",
            colorscale="YlOrRd", marker_opacity=0.75, marker_line_width=0.3,
            colorbar=dict(title="tonnes", tickvals=ticks, ticktext=[f"{10**v:,.0f}" for v in ticks]),
            visible=(i == 0), name=cat,
        ))
    buttons = [
        dict(label=cat.title()[:45], method="update",
             args=[{"visible": [j == i for j in range(len(cats))]}])
        for i, cat in enumerate(cats)
    ]
    fig.update_layout(
        map=dict(style="carto-positron", center=dict(lat=52.9, lon=-1.5), zoom=5),
        margin=dict(l=0, r=0, t=10, b=0), height=650,
        updatemenus=[dict(type="dropdown", buttons=buttons, x=0.01, y=0.99,
                          xanchor="left", yanchor="top")],
        annotations=[dict(text=MAP_NOTE, xref="paper", yref="paper", x=0, y=0,
                          xanchor="left", yanchor="bottom", showarrow=False,
                          font=dict(size=9, color="grey"))],
    )
    return fig
