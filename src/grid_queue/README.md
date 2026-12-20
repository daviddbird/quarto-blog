# grid_queue

Data for the grid connection queue post (`projects/grid-queue/`).

1. `python -m src.grid_queue.fetch`  download the latest NESO TEC register to `data/raw/grid-queue/`
2. `python -m src.grid_queue.build`  write `data/interim/grid_queue/tec_projects.parquet`
3. `python -m src.grid_queue.boundaries`  convert NESO's DNO licence area GeoJSON (saved by hand in
   `data/raw/grid-queue/`) to `data/interim/grid_queue/dno_areas.geojson` for the map

`ofgem.py` holds the data centre figures typed in from Ofgem's 7 December 2026 queue
analysis, which has no downloadable data. Raw and interim data are gitignored.
