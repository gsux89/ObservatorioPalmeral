"""
palmeral.utils
==============
Shared utilities used across all palmeral submodules.

Submodules (planned)
--------------------
config      — Load and validate config/config.yaml; expose a typed Settings object.
crs         — CRS constants and reproject helpers (EPSG:25830 ↔ EPSG:4326).
io          — GeoPackage, Parquet, GeoJSON read/write helpers with consistent defaults.
logging     — Structured logging setup (stdlib logging + optional structlog).
paths       — Resolve project-relative data paths from config.
dates       — Month/period helpers (parse "YYYY-MM", iterate month ranges).
quality     — Shared data quality flag constants and validation helpers.

TODO: implement config.py     — pydantic-settings or pyyaml config loader
TODO: implement crs.py        — EPSG constants + rasterio/pyproj reproject helpers
TODO: implement io.py         — thin wrappers around geopandas / pandas IO
TODO: implement paths.py      — resolve data/raw, data/processed, etc. from config
TODO: implement dates.py      — month iteration, ISO-8601 period parsing
"""
