"""
palmeral.indicators.zonal
=========================
Shared helper for computing zonal statistics from a COG raster over
a set of polygon features.

Uses ``rasterstats`` which reads only the pixels overlapping each polygon
window from the COG via HTTP range requests or local file I/O — no full
raster is loaded into memory even for large scenes.

The raster and polygons must share the same CRS (EPSG:25830); polygons are
reprojected automatically if they arrive in a different CRS.
"""

from __future__ import annotations

import logging
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterstats import zonal_stats

logger = logging.getLogger(__name__)

_NODATA = -9_999.0
_MIN_VALID_PIXELS = 5


# ── Custom aggregators for rasterstats.add_stats ──────────────────────────────


def _median_agg(arr: np.ma.MaskedArray) -> float | None:
    valid = arr.compressed()
    return float(np.median(valid)) if valid.size > 0 else None


def _std_agg(arr: np.ma.MaskedArray) -> float | None:
    valid = arr.compressed()
    return float(np.std(valid)) if valid.size > 0 else None


# ── Main function ─────────────────────────────────────────────────────────────


def zonal_stats_from_cog(
    cog_path: Path,
    polygons: gpd.GeoDataFrame,
    *,
    nodata: float = _NODATA,
    all_touched: bool = False,
    unit_id_col: str = "huerto_id",
) -> pd.DataFrame:
    """
    Compute per-polygon zonal statistics from a COG raster.

    Parameters
    ----------
    cog_path : Path
        Cloud-Optimised GeoTIFF produced by the ingest pipeline. The raster is
        expected to be a single-band float32 with nodata = -9999.
    polygons : gpd.GeoDataFrame
        Polygon layer. Reprojected to match the raster CRS if needed.
    nodata : float
        Nodata sentinel value in the raster (default -9999.0).
    all_touched : bool
        If True, every pixel whose boundary touches the polygon is included.
        Useful for small huertos where strict rasterisation yields 0 pixels.
    unit_id_col : str
        Column in *polygons* to use as the row identifier in the output.

    Returns
    -------
    pd.DataFrame
        One row per polygon with columns:
        ``unit_id``, ``mean``, ``median``, ``std``, ``min``, ``max``,
        ``n_valid_pixels``, ``n_total_pixels``.

        Rows with ``n_valid_pixels == 0`` have NaN for all value columns.

    Raises
    ------
    FileNotFoundError
        If *cog_path* does not exist.
    KeyError
        If *unit_id_col* is not a column in *polygons*.
    """
    if not cog_path.exists():
        raise FileNotFoundError(f"COG not found: {cog_path}")

    if unit_id_col not in polygons.columns:
        raise KeyError(
            f"Column '{unit_id_col}' not in polygon layer. "
            f"Available: {list(polygons.columns)}"
        )

    # Ensure polygons match the raster CRS
    with rasterio.open(cog_path) as src:
        raster_crs = src.crs.to_string()

    if polygons.crs is None or polygons.crs.to_string() != raster_crs:
        logger.debug("Reprojecting polygons from %s → %s", polygons.crs, raster_crs)
        polygons = polygons.to_crs(raster_crs)

    unit_ids = polygons[unit_id_col].tolist()

    raw = zonal_stats(
        polygons.geometry,
        str(cog_path),
        stats=["mean", "min", "max", "count", "nodata"],
        add_stats={"median": _median_agg, "std": _std_agg},
        nodata=nodata,
        all_touched=all_touched,
    )

    rows = []
    for unit_id, stat in zip(unit_ids, raw):
        n_valid = int(stat.get("count") or 0)
        n_nodata = int(stat.get("nodata") or 0)
        rows.append(
            {
                "unit_id": str(unit_id),
                "mean": stat.get("mean"),
                "median": stat.get("median"),
                "std": stat.get("std"),
                "min": stat.get("min"),
                "max": stat.get("max"),
                "n_valid_pixels": n_valid,
                "n_total_pixels": n_valid + n_nodata,
            }
        )

    df = pd.DataFrame(rows)

    n_zero = (df["n_valid_pixels"] == 0).sum()
    if n_zero > 0:
        logger.warning(
            "%d/%d polygons have 0 valid pixels in %s",
            n_zero,
            len(df),
            cog_path.name,
        )

    n_thin = ((df["n_valid_pixels"] > 0) & (df["n_valid_pixels"] < _MIN_VALID_PIXELS)).sum()
    if n_thin > 0:
        logger.debug(
            "%d polygons have fewer than %d valid pixels — will be flagged unreliable",
            n_thin,
            _MIN_VALID_PIXELS,
        )

    return df
