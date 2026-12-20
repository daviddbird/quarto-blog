"""Fetch the NESO Transmission Entry Capacity (TEC) register.

Source: NESO data portal (CKAN API, https://api.neso.energy), NESO Open Data Licence.
Dataset: transmission-entry-capacity-tec-register, resource "TEC Register".
NESO updates it twice a week (Tuesdays and Fridays).

Run from the repo root:
    python -m src.grid_queue.fetch

Output
    data/raw/grid-queue/tec-register-YYYY-MM-DD.csv   (date of download)

You can also download the CSV by hand from
https://www.neso.energy/data-portal/transmission-entry-capacity-tec-register
and save it in the same folder; build.py reads the newest CSV there.
"""
from datetime import date
from pathlib import Path

import requests

NESO = "https://api.neso.energy/api/3/action"
DATASET = "transmission-entry-capacity-tec-register"
RAW = Path("data/raw/grid-queue")


def resource_url() -> str:
    r = requests.get(f"{NESO}/package_show", params={"id": DATASET}, timeout=60)
    r.raise_for_status()
    for res in r.json()["result"]["resources"]:
        if res.get("format", "").upper() == "CSV" and res.get("name", "").strip().lower() == "tec register":
            return res["url"]
    raise RuntimeError("TEC Register CSV resource not found in NESO package metadata")


def main() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    url = resource_url()
    out = RAW / f"tec-register-{date.today():%Y-%m-%d}.csv"
    r = requests.get(url, timeout=120)
    r.raise_for_status()
    out.write_bytes(r.content)
    print(f"saved {out} ({len(r.content) / 1e3:,.0f} kB) from {url}")


if __name__ == "__main__":
    main()
