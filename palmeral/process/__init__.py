"""
palmeral.process
================
Transform raw scenes (data/raw/) into analysis-ready intermediates (data/interim/).

Responsibilities
----------------
- Apply cloud and cloud-shadow masks using the SCL band (Sentinel-2) or
  pixel_qa band (Landsat).
- Clip rasters to the Palmeral AOI bounding box (with a small buffer).
- Reproject all data to the analysis CRS (EPSG:25830).
- Build monthly median composites from multi-scene stacks.
- Write outputs as GeoTIFF to data/interim/. Files here are reproducible from
  data/raw/ and can be deleted to reclaim disk space.

This module never writes to data/processed/ or data/outputs/.

TODO: implement mask.py       — cloud/shadow masking per sensor type
TODO: implement clip.py       — AOI clip + buffer using shapely / rasterio
TODO: implement reproject.py  — CRS warp to EPSG:25830
TODO: implement composite.py  — monthly median composite from scene stack
"""
