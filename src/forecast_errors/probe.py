"""One-off probe of candidate forecast and outturn sources (not part of the page build).

Checks what each endpoint returns, how far back it goes and how wide a date range
it accepts, so fetch.py can be written against real behaviour.

    python -m src.forecast_errors.probe
"""
import requests

ELEXON = "https://data.elexon.co.uk/bmrs/api/v1"
NESO = "https://api.neso.energy/api/3/action"

s = requests.Session()
s.headers["User-Agent"] = "davidbird.org forecast-errors probe"

TIME_KEYS = ["startTime", "publishTime", "settlementDate", "Datetime", "Datetime_GMT"]


def show(label, url, params=None):
    print(f"\n== {label}")
    try:
        r = s.get(url, params=params, timeout=120)
    except requests.RequestException as e:
        print(f"  request failed: {e}")
        return None
    print(f"  HTTP {r.status_code}")
    if r.status_code != 200:
        print(f"  {r.text[:300]}")
        return None
    try:
        payload = r.json()
    except ValueError:
        print(f"  not JSON: {r.text[:200]}")
        return None
    rows = payload.get("data", payload) if isinstance(payload, dict) else payload
    if isinstance(rows, list):
        print(f"  rows: {len(rows):,}")
        if rows and isinstance(rows[0], dict):
            print(f"  keys: {list(rows[0])}")
            for k in TIME_KEYS:
                vals = [x[k] for x in rows if x.get(k)]
                if vals:
                    print(f"  {k}: {min(vals)} .. {max(vals)}")
            print(f"  first: {rows[0]}")
    return payload


def neso_sql(label, sql):
    p = show(label, f"{NESO}/datastore_search_sql", {"sql": sql})
    if p and "result" in p:
        for rec in p["result"]["records"][:12]:
            print(f"  {rec}")


def neso_package(ds):
    p = show(f"NESO package {ds}", f"{NESO}/datapackage_show", {"id": ds})
    if p and "result" in p:
        for res in p["result"]["resources"]:
            print(f"  - {res.get('name')} | {res.get('path')}")


def elexon_probes():
    # History depth: old and recent single days
    for ds in ["WINDFOR", "NDF", "TSDF", "AGWS", "DGWS"]:
        for day in ["2019-01-15", "2023-01-15", "2026-12-01"]:
            show(f"Elexon {ds} published {day}", f"{ELEXON}/datasets/{ds}",
                 {"publishDateTimeFrom": f"{day}T00:00Z", "publishDateTimeTo": f"{day}T23:59Z"})
    # Range limits: 7, 8 and 31 days
    for ds in ["INDO", "WINDFOR"]:
        for a, b in [("2024-01-01", "2024-01-08"), ("2024-01-01", "2024-01-09"), ("2024-01-01", "2024-02-01")]:
            show(f"Elexon {ds} range {a}..{b}", f"{ELEXON}/datasets/{ds}",
                 {"publishDateTimeFrom": f"{a}T00:00Z", "publishDateTimeTo": f"{b}T00:00Z"})
    for a, b in [("2019-01-01", "2019-01-07"), ("2024-01-01", "2024-01-31")]:
        show(f"Elexon FUELHH {a}..{b}", f"{ELEXON}/datasets/FUELHH",
             {"settlementDateFrom": a, "settlementDateTo": b, "fuelType": "WIND"})
    show("Elexon wind forecast history (opinionated)", f"{ELEXON}/forecast/generation/wind/history",
         {"publishTime": "2024-01-15T09:00Z"})
    show("Elexon day-ahead wind and solar (opinionated)", f"{ELEXON}/forecast/generation/wind-and-solar/day-ahead",
         {"from": "2024-01-15T00:00Z", "to": "2024-01-16T00:00Z", "processType": "day ahead"})


def neso_probes():
    for ds in ["day-ahead-wind-forecast", "1-day-ahead-demand-forecast",
               "day-ahead-half-hourly-demand-forecast-performance",
               "embedded-wind-and-solar-forecasts", "historic-demand-data"]:
        neso_package(ds)
    wind = "7524ec65-f782-4258-aaf8-5b926c17b966"
    neso_sql("NESO DA wind: coverage",
             f'SELECT min("Datetime_GMT") AS first, max("Datetime_GMT") AS last, count(*) AS n, '
             f'count(DISTINCT "Datetime_GMT") AS targets FROM "{wind}"')
    neso_sql("NESO DA wind: forecasts per target, by year",
             f'SELECT date_part(\'year\', "Datetime_GMT"::timestamp) AS yr, count(*) AS n, '
             f'count(DISTINCT "Datetime_GMT") AS targets, max("Capacity") AS max_cap FROM "{wind}" GROUP BY 1 ORDER BY 1')
    neso_sql("NESO DA wind: lead time sample",
             f'SELECT "Datetime_GMT", "Forecast_Timestamp", "Incentive_forecast", "Capacity" FROM "{wind}" '
             f'WHERE "Datetime_GMT" >= \'2024-01-15\' ORDER BY 1 LIMIT 6')
    perf = "08e41551-80f8-4e28-a416-ea473a695db9"
    neso_sql("NESO DA demand performance: coverage",
             f'SELECT min("Datetime") AS first, max("Datetime") AS last, count(*) AS n, avg("APE") AS mape FROM "{perf}"')
    neso_sql("NESO DA demand performance: sample",
             f'SELECT * FROM "{perf}" ORDER BY "Datetime" DESC LIMIT 3')
    cp = "9847e7bb-986e-49be-8138-717b25933fbb"
    neso_sql("NESO DA demand cardinal points: sample", f'SELECT * FROM "{cp}" LIMIT 3')


if __name__ == "__main__":
    neso_probes()
    elexon_probes()
