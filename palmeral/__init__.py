"""
Observatorio del Palmeral de Elche
===================================
Earth Observation monitoring platform for the Palmeral de Elche UNESCO palm grove.

Submodules
----------
ingest      — Download and cache raw EO scenes (STAC, optional GEE).
process     — Cloud masking, reprojection, compositing.
indicators  — Compute per-huerto indicators (NDVI, NDWI, LST, …).
api         — FastAPI application serving precomputed outputs.
bulletin    — Generate monthly HTML/PDF bulletin reports.
utils       — Shared helpers (CRS, IO, logging, config loading).
"""

__version__ = "0.1.0-prototype"
