"""Build project-level tables from the newest TEC register CSV.

The register has one row per project stage; staged projects appear on several
rows with a rising "Cumulative Total Capacity (MW)". Each project is counted once,
at its largest cumulative capacity, taking status and date from that row.
Where some stages are already built, queue_mw is the capacity still to connect.

Run from the repo root (after fetch, or after saving the CSV by hand):
    python -m src.grid_queue.build

Outputs (data/interim/grid_queue/)
    tec_projects.parquet   one row per project
    tec_source.txt         which CSV the outputs were built from
"""
from pathlib import Path

import duckdb
import pandas as pd

RAW = Path("data/raw/grid-queue")
OUT = Path("data/interim/grid_queue")

RENAME = {
    "Project Name": "project_name",
    "Customer Name": "customer_name",
    "Connection Site": "connection_site",
    "Project Status": "status",
    "Agreement Type": "agreement_type",
    "HOST TO": "host_to",
    "Plant Type": "plant_type",
    "Project ID": "project_id",
    "Project Number": "project_number",
    "Gate": "gate",
    "Cumulative Total Capacity (MW)": "mw",
    "MW Effective From": "effective_from",
}

STAGE_ORDER = ["Scoping", "Awaiting Consents", "Consents Approved",
               "Under Construction/Commissioning", "Built"]


def newest_csv() -> Path:
    files = sorted(RAW.glob("*.csv"), key=lambda p: p.stat().st_mtime)
    if not files:
        raise FileNotFoundError(f"no CSV in {RAW}; run python -m src.grid_queue.fetch")
    return files[-1]


def load(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, encoding="utf-8-sig").rename(columns=RENAME)
    df["effective_from"] = pd.to_datetime(df["effective_from"], dayfirst=True, errors="coerce")
    df["mw"] = pd.to_numeric(df["mw"], errors="coerce")
    return df


def to_projects(df: pd.DataFrame) -> pd.DataFrame:
    p = (df.sort_values(["project_id", "mw"])
           .groupby("project_id", as_index=False).tail(1)
           [list(RENAME.values())]
           .reset_index(drop=True))
    # Partly built projects: the built stages are connected, only the rest is queue
    built_mw = (df[df["status"].eq("Built")].groupby("project_id")["mw"].max()
                .rename("built_mw"))
    p = p.merge(built_mw, on="project_id", how="left")
    p["built_mw"] = p["built_mw"].fillna(0).clip(upper=p["mw"])
    p["queue_mw"] = p["mw"] - p["built_mw"]
    p["gw"] = p["mw"] / 1000
    p["queue_gw"] = p["queue_mw"] / 1000
    p["built"] = p["queue_mw"].eq(0)
    p["status"] = pd.Categorical(p["status"], STAGE_ORDER, ordered=True)
    p["connect_year"] = p["effective_from"].dt.year.astype("Int64")
    p["year_band"] = pd.cut(p["connect_year"], [0, 2030, 2035, 2100],
                            labels=["by 2030", "2031-35", "2036 or later"])
    p["gate"] = p["gate"].map({1.0: "Gate 1", 2.0: "Gate 2"}).fillna("no gate yet")
    p["is_wind"] = p["plant_type"].str.contains("Wind", na=False)
    p["is_storage"] = p["plant_type"].str.contains("Storage", na=False)
    p["scotland"] = p["host_to"].isin(["SPT", "SHET"])
    return p


def main() -> None:
    src = newest_csv()
    p = to_projects(load(src))
    OUT.mkdir(parents=True, exist_ok=True)
    out = p.assign(status=p["status"].astype(str), year_band=p["year_band"].astype(str))  # noqa: F841
    duckdb.sql(f"COPY out TO '{OUT / 'tec_projects.parquet'}' (FORMAT parquet)")
    (OUT / "tec_source.txt").write_text(src.name + "\n")
    print(f"{src.name}: {len(p):,} projects, {p['gw'].sum():,.1f} GW in total, "
          f"{p['queue_gw'].sum():,.1f} GW still to connect")


if __name__ == "__main__":
    main()
