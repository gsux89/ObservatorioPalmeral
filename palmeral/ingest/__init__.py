"""
palmeral.ingest
===============
Retrieve raw EO data from external sources and store it under data/raw/.

Responsibilities
----------------
- Query STAC catalogues (Element84 / Planetary Computer) for Sentinel-2 and
  Landsat scenes covering the Palmeral AOI.
- Download or stream scenes as Cloud-Optimised GeoTIFFs (COG) into data/raw/.
- Optionally delegate composite generation to Google Earth Engine (use_gee=true
  in config) and export results to data/raw/.
- Record provenance metadata (scene IDs, dates, cloud cover) alongside each file.

Nothing in this module modifies data beyond data/raw/. It never writes to
data/interim/, data/processed/, or data/outputs/.

TODO: implement stac_query.py  — build STAC search with AOI + date filter
TODO: implement download.py    — download COG scenes via odc-stac / pystac-client
TODO: implement gee_export.py  — optional GEE composite export (earthengine-api)
TODO: implement provenance.py  — write per-scene JSON sidecar with metadata
"""
