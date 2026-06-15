"""
palmeral.ingest.landsat_lst
============================
Fetch Landsat 8 and 9 Collection 2 Level-2 surface-temperature products,
apply QA cloud masking, convert DN to °C, build monthly composites, and
write Cloud-Optimised GeoTIFFs for the Palmeral de Elche AOI.

Two output layers per month
----------------------------
lst         — Monthly composite Land Surface Temperature in °C (median or
              clear-sky mean).  Clipped to AOI, reprojected to EPSG:25830.
lst_anom    — Per-pixel departure from the AOI spatial mean for that month
              (positive = warmer than local average, negative = cooler).
              Used for the urban-heat/heat-island comparison later.

Output file naming (docs/data-sources/naming-conventions.md)
-------------------------------------------------------------
    data/processed/lst/lst_l89_monthly_2024-06_composite.tif
    data/processed/lst/lst_l89_monthly_2024-06_composite.json
    data/processed/lst/lst_anom_l89_monthly_2024-06_composite.tif
    data/processed/lst/lst_anom_l89_monthly_2024-06_composite.json

DN → °C conversion (official USGS Collection 2 formula)
--------------------------------------------------------
    ST_K   = ST_B10_DN × 0.00341802 + 149.0      (Kelvin)
    ST_C   = ST_K − 273.15                         (Celsius)

Fill value (DN = 0) and saturated pixels (DN = 65535) are set to NaN before
the temperature conversion.

QA cloud mask
-------------
Pixels are masked when ANY of the following QA_PIXEL bits are set:
    Bit 0 — Fill
    Bit 3 — Cloud
    Bit 4 — Cloud Shadow
Bit 2 (Cirrus) and Bit 1 (Dilated Cloud) are excluded by default but can be
added via the clear_qa_bits config key for stricter masking.

Spatial resolution caveat
--------------------------
Landsat ST_B10 originates from the TIRS instrument at ~100 m ground resolution.
The band is then resampled (cubic convolution) to 30 m to align with the OLI
optical bands.  The 30 m pixels do NOT represent 30 m thermal detail — the
effective spatial resolution for surface temperature is closer to 100 m.
For small huertos (< 3 × 3 pixels ≈ 90 m × 90 m), zonal statistics will
include mixed-pixel contamination from adjacent land cover.

Revisit and scene-count caveat
-------------------------------
Landsat 8 has a 16-day repeat cycle; Landsat 9 has the same orbit offset by
~8 days, giving an effective combined revisit of ~8 days.  After cloud
filtering, a monthly composite typically contains 1–4 usable scenes over
Elche.  Single-scene months are NOT suppressed — they are flagged in the
sidecar JSON (n_scenes_used < 2).  Always check n_scenes_used before
interpreting a monthly composite as representative.

Supported STAC endpoints
-------------------------
* Microsoft Planetary Computer   https://planetarycomputer.microsoft.com/api/stac/v1
  collection: landsat-c2-l2   (covers L8 and L9, Tier 1)
* Element84 Earth Search v1      https://earth-search.aws.element84.com/v1
  collection: landsat-c2-l2   (if available; check endpoint before use)

Configure via config/config.yaml  sources.stac.endpoint and
sources.stac.collections.landsat.

Optional GEE backend
--------------------
Set sources.use_gee: true to use Google Earth Engine.  Requires the [gee]
optional dependency and an initialised EE project (GEE_PROJECT env var).

CLI usage
---------
    # LST and anomaly, single month
    python -m palmeral.ingest.landsat_lst --start 2024-07 --end 2024-07

    # Only absolute LST, full summer
    python -m palmeral.ingest.landsat_lst --start 2024-06 --end 2024-08 \\
        --layer lst

    # Use GEE backend with verbose logging
    python -m palmeral.ingest.landsat_lst --start 2024-07 --gee -v
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import tempfile
from calendar import monthrange
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
import rasterio.shutil as rio_shutil
import yaml
from pyproj import Transformer
from rasterio.crs import CRS
from rasterio.enums import Resampling

# ── Logging ───────────────────────────────────────────────────────────────────

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    level=logging.INFO,
    stream=sys.stdout,
)
logger = logging.getLogger(__name__)

# ── Project paths ─────────────────────────────────────────────────────────────

_ROOT = Path(__file__).resolve().parents[2]
CONFIG_FILE = _ROOT / "config" / "config.yaml"
PROCESSED_DIR = _ROOT / "data" / "processed" / "lst"

# ── Physical / radiometric constants ─────────────────────────────────────────

# USGS Landsat Collection 2 Level-2 ST_B10 scaling
# Source: LSDS-1619 Landsat Collection 2 Level-2 Science Product Guide v3.0
ST_SCALE = 0.00341802   # multiplicative (DN → Kelvin)
ST_OFFSET = 149.0        # additive (Kelvin)
K_TO_C = -273.15         # Kelvin → Celsius offset

# Valid DN range: 0 = fill/nodata, 65535 = saturated
ST_VALID_MIN_DN = 1
ST_VALID_MAX_DN = 65534

# Physically plausible LST range (°C) — reject obvious artefacts
LST_MIN_C = -40.0
LST_MAX_C = 80.0

# ── QA_PIXEL bitmask ──────────────────────────────────────────────────────────

# Bit positions in QA_PIXEL (0 = LSB)
_QA_FILL_BIT         = 0
_QA_DILATED_BIT      = 1
_QA_CIRRUS_BIT       = 2
_QA_CLOUD_BIT        = 3
_QA_CLOUD_SHADOW_BIT = 4
_QA_SNOW_BIT         = 5
_QA_CLEAR_BIT        = 6
_QA_WATER_BIT        = 7

# Bits that MUST be 0 for a pixel to be considered cloud-free.
# Fill + Cloud + Cloud Shadow are the minimum set.
# Add _QA_DILATED_BIT and _QA_CIRRUS_BIT for stricter masking.
CLOUD_QA_MASK: int = (
    (1 << _QA_FILL_BIT) |
    (1 << _QA_CLOUD_BIT) |
    (1 << _QA_CLOUD_SHADOW_BIT)
)

# ── Band names & aliases ──────────────────────────────────────────────────────

# Canonical name → list of asset names to try (Planetary Computer first)
BAND_ALIASES: dict[str, list[str]] = {
    "ST_B10":    ["ST_B10",    "st_b10",    "lwir11",   "st",   "surface_temperature"],
    "QA_PIXEL":  ["QA_PIXEL",  "qa_pixel",  "qa",       "pixel_qa"],
}

ALL_LAYERS = ["lst", "anom"]

# ── CRS ───────────────────────────────────────────────────────────────────────

CRS_ANALYSIS = "EPSG:25830"
CRS_WEB      = "EPSG:4326"

# ── COG write profile (shared with sentinel2.py) ─────────────────────────────

_COG_PROFILE: dict[str, Any] = {
    "driver":     "GTiff",
    "dtype":      "float32",
    "compress":   "deflate",
    "predictor":  3,
    "tiled":      True,
    "blockxsize": 512,
    "blockysize": 512,
    "interleave": "band",
}
_COG_NODATA = -9_999.0

# ── Config helpers ────────────────────────────────────────────────────────────


def _load_config(path: Path | None = None) -> dict[str, Any]:
    cfg_path = path or CONFIG_FILE
    if not cfg_path.exists():
        logger.warning("Config not found at %s; using defaults.", cfg_path)
        return {}
    with cfg_path.open() as fh:
        return yaml.safe_load(fh) or {}


def _aoi_bbox_4326(cfg: dict) -> tuple[float, float, float, float]:
    bbox = cfg.get("aoi", {}).get("bbox", [-0.720, 38.255, -0.670, 38.280])
    return tuple(bbox)  # type: ignore[return-value]


def _stac_cfg(cfg: dict) -> dict:
    return cfg.get("sources", {}).get("stac", {})


def _period_daterange(period: str) -> tuple[str, str]:
    """Return (start_date, end_date) strings for a YYYY-MM period."""
    year, month = int(period[:4]), int(period[5:7])
    last_day = monthrange(year, month)[1]
    return f"{period}-01", f"{period}-{last_day:02d}"


def _iter_months(start: str, end: str) -> list[str]:
    sy, sm = int(start[:4]), int(start[5:7])
    ey, em = int(end[:4]), int(end[5:7])
    months: list[str] = []
    y, m = sy, sm
    while (y, m) <= (ey, em):
        months.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            m, y = 1, y + 1
    return months


def _output_stem(variable: str, period: str) -> str:
    """Build the filename stem: {variable}_l89_monthly_{period}_composite."""
    return f"{variable}_l89_monthly_{period}_composite"


# ── STAC search ───────────────────────────────────────────────────────────────


def search_stac_scenes(
    period: str,
    bbox_4326: tuple[float, float, float, float],
    endpoint: str,
    collection: str,
    max_cloud_cover: float = 70.0,
) -> Any:  # pystac.ItemCollection
    """
    Search a STAC catalogue for Landsat C2 L2 scenes over the AOI.

    Searches a single collection that is expected to contain both Landsat 8
    and Landsat 9 items (as on Planetary Computer and Earth Search).

    Parameters
    ----------
    period : str
        Month to search in YYYY-MM format.
    bbox_4326 : tuple
        AOI bounding box (lon_min, lat_min, lon_max, lat_max) in WGS-84.
    endpoint : str
        STAC API root URL.
    collection : str
        STAC collection ID (e.g. 'landsat-c2-l2').
    max_cloud_cover : float
        Maximum scene-level cloud cover to accept (0–100).

    Returns
    -------
    pystac.ItemCollection
        Matching items sorted by datetime.  Logs sensor breakdown prominently
        because Landsat monthly composites can have very few clear scenes.
    """
    try:
        from pystac_client import Client as StacClient
    except ImportError:
        raise ImportError("pystac-client is required: pip install pystac-client")

    start_date, end_date = _period_daterange(period)
    logger.info(
        "Landsat STAC search: %s | %s → %s | cloud ≤ %.0f%%",
        collection, start_date, end_date, max_cloud_cover,
    )

    client = StacClient.open(endpoint)
    search = client.search(
        collections=[collection],
        bbox=list(bbox_4326),
        datetime=f"{start_date}/{end_date}",
        query={"eo:cloud_cover": {"lte": max_cloud_cover}},
        max_items=200,
    )

    items = search.item_collection()

    # ── Scene-count breakdown ─────────────────────────────────────────────────
    # Log L8 vs L9 counts explicitly because sparse monthly composites are
    # a significant source of uncertainty for LST.
    l8_items = [i for i in items if "LC08" in i.id or "landsat-8" in i.id.lower()]
    l9_items = [i for i in items if "LC09" in i.id or "landsat-9" in i.id.lower()]
    other    = len(items) - len(l8_items) - len(l9_items)

    logger.info(
        "Found %d scene(s) total: L8=%d  L9=%d  other=%d  "
        "(cloud ≤ %.0f%% | revisit note: combined L8+L9 ≈ 8-day, "
        "so expect 2–4 cloud-free scenes per month)",
        len(items), len(l8_items), len(l9_items), other, max_cloud_cover,
    )
    if len(items) == 0:
        logger.warning(
            "%s: zero Landsat scenes found.  "
            "Possible causes: cloud filter too strict, endpoint unavailable, "
            "or collection does not cover this path/row.  "
            "Elche WRS-2 tiles: Path 199, Rows 033–034.",
            period,
        )
    elif len(items) == 1:
        logger.warning(
            "%s: only 1 scene available.  The composite will be a single "
            "observation — interpret with caution and check n_scenes_used "
            "in the JSON sidecar.",
            period,
        )

    return items


# ── Band loading ──────────────────────────────────────────────────────────────


def _resolve_band_names(item: Any, wanted: list[str]) -> dict[str, str]:
    """
    Map canonical band names to asset keys present in the STAC item.

    Tries BAND_ALIASES in order for each canonical name.  Raises KeyError
    with a helpful message if a band cannot be resolved.
    """
    asset_keys = set(item.assets.keys())
    resolved: dict[str, str] = {}
    for band in wanted:
        found: str | None = None
        for alias in BAND_ALIASES.get(band, [band]):
            if alias in asset_keys:
                found = alias
                break
        if found is None:
            raise KeyError(
                f"Band '{band}' not found in STAC item '{item.id}'. "
                f"Tried: {BAND_ALIASES.get(band, [band])}. "
                f"Available assets: {sorted(asset_keys)}. "
                "Update BAND_ALIASES in landsat_lst.py or check your STAC endpoint."
            )
        resolved[band] = found
    return resolved


def load_bands(
    items: Any,  # pystac.ItemCollection
    bbox_4326: tuple[float, float, float, float],
    resolution_m: int = 30,
) -> Any | None:  # xr.Dataset | None
    """
    Stream ST_B10 and QA_PIXEL from STAC COGs into an xarray Dataset.

    Only the AOI window is read via HTTP range requests — no full-scene
    download occurs.  The dataset is returned in EPSG:25830 at 30 m.
    ST_B10 is kept as raw DN (uint16) for now; conversion to °C is applied
    after cloud masking to avoid wasting compute on masked pixels.

    Parameters
    ----------
    items : pystac.ItemCollection
        Result of search_stac_scenes.
    bbox_4326 : tuple
        AOI bounding box in WGS-84.
    resolution_m : int
        Output resolution in metres (default 30 for Landsat native).

    Returns
    -------
    xr.Dataset or None on failure.
    """
    try:
        import odc.stac
    except ImportError:
        raise ImportError("odc-stac is required: pip install odc-stac")

    if not items or len(items) == 0:
        return None

    first_item = list(items)[0]
    try:
        resolved = _resolve_band_names(first_item, ["ST_B10", "QA_PIXEL"])
    except KeyError as exc:
        logger.error("Band resolution failed: %s", exc)
        return None

    load_list = [resolved["ST_B10"], resolved["QA_PIXEL"]]

    logger.info(
        "Loading ST_B10 + QA_PIXEL at %d m over bbox %s …",
        resolution_m, bbox_4326,
    )

    try:
        ds = odc.stac.load(
            items,
            bands=load_list,
            crs=CRS_ANALYSIS,
            resolution=resolution_m,
            bbox=list(bbox_4326),
            groupby="solar_day",
            # QA_PIXEL is categorical — must not interpolate
            resampling={
                resolved["ST_B10"]:   "bilinear",
                resolved["QA_PIXEL"]: "nearest",
            },
            chunks={"time": 1, "y": 1024, "x": 1024},
        )
    except Exception as exc:
        logger.error("odc.stac.load failed: %s", exc)
        return None

    # Rename back to canonical names regardless of what the asset was called
    rename_map = {v: k for k, v in resolved.items()}
    ds = ds.rename_vars(rename_map)

    logger.info(
        "Dataset loaded: %d time step(s), shape y=%d × x=%d.",
        ds.dims.get("time", 0),
        ds.dims.get("y", 0),
        ds.dims.get("x", 0),
    )
    return ds


# ── Cloud masking ─────────────────────────────────────────────────────────────


def apply_qa_cloud_mask(
    ds: Any,  # xr.Dataset
    cloud_qa_mask: int = CLOUD_QA_MASK,
) -> tuple[Any, float]:
    """
    Mask pixels where any of the cloud/fill bits in QA_PIXEL are set.

    The ST_B10 band is set to NaN wherever ``(QA_PIXEL & cloud_qa_mask) != 0``.
    QA_PIXEL itself is retained for diagnostics.

    Parameters
    ----------
    ds : xr.Dataset
        Dataset from load_bands containing 'ST_B10' and 'QA_PIXEL'.
    cloud_qa_mask : int
        Bitmask of QA bits that indicate contaminated pixels.
        Default: Fill | Cloud | Cloud Shadow (bits 0, 3, 4).

    Returns
    -------
    (masked_ds, valid_pixel_fraction)
    """
    import xarray as xr

    qa = ds["QA_PIXEL"]
    st = ds["ST_B10"]

    # Build cloud-free boolean mask: True where pixel is good
    cloudy = (qa & cloud_qa_mask) != 0
    clear  = ~cloudy

    n_total = int(clear.size)
    n_valid = int(clear.values.sum())
    valid_fraction = n_valid / n_total if n_total > 0 else 0.0

    logger.info(
        "QA cloud mask: %.1f%% valid pixels  "
        "(mask bits: fill=%s cloud=%s shadow=%s).",
        valid_fraction * 100,
        bool(cloud_qa_mask & (1 << _QA_FILL_BIT)),
        bool(cloud_qa_mask & (1 << _QA_CLOUD_BIT)),
        bool(cloud_qa_mask & (1 << _QA_CLOUD_SHADOW_BIT)),
    )

    masked_ds = ds.copy()
    # Apply mask: set ST_B10 to NaN (float32) where cloudy
    masked_ds["ST_B10"] = (
        st.astype("float32").where(clear)
    )

    return masked_ds, valid_fraction


# ── DN → °C conversion ────────────────────────────────────────────────────────


def dn_to_celsius(st_dn: Any) -> Any:  # xr.DataArray → xr.DataArray
    """
    Convert ST_B10 digital numbers to Celsius using the official
    USGS Landsat Collection 2 Level-2 formula.

    Formula
    -------
        ST_K = DN × 0.00341802 + 149.0
        ST_C = ST_K − 273.15

    Fill values (DN = 0) and saturated values (DN = 65535) are already
    NaN at this stage (set by apply_qa_cloud_mask).  As a belt-and-braces
    check, any remaining DN outside [1, 65534] is also masked, and values
    outside [LST_MIN_C, LST_MAX_C] (which would be physical artefacts)
    are also removed.

    Parameters
    ----------
    st_dn : xr.DataArray
        ST_B10 values as float32 (NaN where cloudy).

    Returns
    -------
    xr.DataArray of LST in °C (float32).
    """
    import xarray as xr

    # Belt-and-braces: mask fill and saturation (already NaN after QA mask,
    # but an upstream reset or different masking order may leave valid-looking
    # zeros or max values in the data).
    valid_dn = (st_dn >= ST_VALID_MIN_DN) & (st_dn <= ST_VALID_MAX_DN)
    st_k = st_dn * ST_SCALE + ST_OFFSET
    st_c = st_k + K_TO_C

    # Remove physically implausible temperatures
    in_range = (st_c >= LST_MIN_C) & (st_c <= LST_MAX_C)
    st_c = st_c.where(valid_dn & in_range)

    return st_c.astype("float32")


# ── Monthly composite ────────────────────────────────────────────────────────


def monthly_composite(
    da: Any,  # xr.DataArray  (time, y, x)
    method: str = "median",
) -> Any:  # xr.DataArray  (y, x)
    """
    Collapse the time dimension to produce a monthly composite of LST.

    NaN pixels (cloud-masked or invalid) are skipped.  Pixels where every
    time step is NaN remain NaN in the output.

    Parameters
    ----------
    da : xr.DataArray
        Dimensions (time, y, x), values in °C.
    method : str
        'median' (default) or 'mean'.  For LST, 'median' is more robust
        to residual cloud contamination (extreme hot pixels).

    Returns
    -------
    xr.DataArray with dimensions (y, x), values in °C.
    """
    n_steps = da.sizes.get("time", 0)
    logger.info(
        "Computing LST %s composite over %d time step(s) …",
        method, n_steps,
    )

    if method == "median":
        out = da.median(dim="time", skipna=True, keep_attrs=True)
    elif method == "mean":
        out = da.mean(dim="time", skipna=True, keep_attrs=True)
    else:
        raise ValueError(f"Unknown composite method '{method}'. Use 'median' or 'mean'.")

    return out.compute()


# ── AOI-mean anomaly ──────────────────────────────────────────────────────────


def compute_aoi_anomaly(
    composite: Any,  # xr.DataArray  (y, x)
) -> tuple[Any, float]:
    """
    Compute per-pixel LST departure from the AOI spatial mean.

    This layer highlights areas that are warmer or cooler than the local
    average for the month — a simple proxy for urban heat-island intensity
    or palm-canopy cooling effects.  It is NOT a temporal anomaly (that
    would require a multi-year baseline); it is a within-month spatial anomaly.

    Parameters
    ----------
    composite : xr.DataArray
        Monthly LST composite in °C.

    Returns
    -------
    (anomaly_da, aoi_mean_celsius)
        anomaly_da : DataArray (y, x) — difference from AOI mean (°C)
        aoi_mean_celsius : scalar float — AOI mean used as reference
    """
    import numpy as np

    valid_values = composite.values[~np.isnan(composite.values)]
    if valid_values.size == 0:
        logger.warning("All pixels are NaN — cannot compute AOI anomaly.")
        return composite * np.nan, float("nan")

    aoi_mean = float(valid_values.mean())
    anomaly = composite - aoi_mean

    n_valid = valid_values.size
    n_total = composite.size
    logger.info(
        "AOI spatial mean: %.2f °C  (over %d/%d valid pixels).",
        aoi_mean, n_valid, n_total,
    )

    return anomaly.astype("float32"), aoi_mean


# ── COG writing ───────────────────────────────────────────────────────────────


def write_cog(
    da: Any,        # xr.DataArray  (y, x)
    output_path: Path,
    nodata: float = _COG_NODATA,
) -> None:
    """
    Write a 2-D DataArray as a Cloud-Optimised GeoTIFF with internal overviews.

    CRS and geotransform are read from the DataArray's rioxarray metadata.
    NaN values are replaced with ``nodata`` in the file header.
    """
    try:
        import rioxarray  # noqa: F401
    except ImportError:
        raise ImportError("rioxarray is required: pip install rioxarray")

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    data = np.where(np.isnan(da.values), nodata, da.values).astype("float32")
    transform = da.rio.transform()
    src_crs = da.rio.crs or CRS.from_epsg(25830)
    height, width = data.shape

    profile = _COG_PROFILE.copy()
    profile.update(
        height=height, width=width, count=1,
        crs=src_crs, transform=transform, nodata=nodata,
    )

    with tempfile.NamedTemporaryFile(suffix=".tif", delete=False) as tmp:
        tmp_path = Path(tmp.name)

    try:
        with rasterio.open(tmp_path, "w", **profile) as dst:
            dst.write(data, 1)
            dst.build_overviews([2, 4, 8, 16, 32], Resampling.average)
            dst.update_tags(ns="rio_overview", resampling="average")

        with rasterio.open(tmp_path) as src:
            rio_shutil.copy(
                src, str(output_path),
                copy_src_overviews=True,
                compress="deflate", predictor=3,
                tiled=True, blockxsize=512, blockysize=512,
                driver="GTiff",
            )

        logger.info("COG written: %s  (%.1f KB)", output_path, output_path.stat().st_size / 1024)

    finally:
        tmp_path.unlink(missing_ok=True)


# ── Metadata sidecar ──────────────────────────────────────────────────────────


def write_sidecar(
    output_path: Path,
    *,
    layer: str,
    period: str,
    items: Any,            # pystac.ItemCollection
    valid_pixel_fraction: float,
    cloud_qa_mask_hex: str,
    resolution_m: int,
    bbox_4326: tuple,
    composite_method: str,
    endpoint: str,
    collection: str,
    aoi_mean_celsius: float | None = None,
    extra: dict | None = None,
) -> Path:
    """
    Write a JSON provenance sidecar alongside the COG.

    Parameters
    ----------
    layer : str
        'lst' or 'lst_anom'.
    aoi_mean_celsius : float | None
        AOI spatial mean from compute_aoi_anomaly (for the anomaly sidecar).
    extra : dict | None
        Any additional key/value pairs to merge into the sidecar.
    """
    sidecar_path = output_path.with_suffix(".json")

    scene_ids    = [item.id for item in items]
    scene_dates  = sorted({
        item.datetime.strftime("%Y-%m-%d")
        for item in items if item.datetime
    })
    scene_clouds = [
        round(item.properties.get("eo:cloud_cover", -1.0), 1)
        for item in items
    ]

    l8_count = sum(1 for i in items if "LC08" in i.id or "landsat-8" in i.id.lower())
    l9_count = sum(1 for i in items if "LC09" in i.id or "landsat-9" in i.id.lower())

    metadata: dict[str, Any] = {
        "product_id": output_path.stem,
        "layer": layer,
        "period": period,
        "source": "landsat-c2-l2",
        "sensor_breakdown": {"landsat8": l8_count, "landsat9": l9_count},
        "stac_endpoint": endpoint,
        "stac_collection": collection,
        "n_scenes_found": len(scene_ids),
        "n_scenes_used": len(scene_dates),  # deduplicated by solar_day grouping
        "scene_ids": scene_ids,
        "scene_dates": scene_dates,
        "scene_cloud_cover_pct": scene_clouds,
        "cloud_qa_mask": cloud_qa_mask_hex,
        "cloud_qa_bits_masked": {
            "fill": bool(CLOUD_QA_MASK & (1 << _QA_FILL_BIT)),
            "cloud": bool(CLOUD_QA_MASK & (1 << _QA_CLOUD_BIT)),
            "cloud_shadow": bool(CLOUD_QA_MASK & (1 << _QA_CLOUD_SHADOW_BIT)),
        },
        "valid_pixel_fraction": round(valid_pixel_fraction, 4),
        "composite_method": composite_method,
        "dn_to_celsius": {
            "scale": ST_SCALE,
            "offset": ST_OFFSET,
            "kelvin_offset": K_TO_C,
            "formula": "ST_C = DN × 0.00341802 + 149.0 − 273.15",
        },
        "crs": CRS_ANALYSIS,
        "resolution_m": resolution_m,
        "effective_spatial_resolution_note": (
            "ST_B10 originates from TIRS at ~100 m. "
            "The 30 m pixels do not represent 30 m thermal detail."
        ),
        "aoi_bbox_4326": list(bbox_4326),
        "nodata_value": _COG_NODATA,
        "output_path": str(output_path.relative_to(_ROOT)),
        "computed_at": datetime.now(timezone.utc).isoformat(),
        "pipeline_version": "0.1.0-prototype",
        "uncertainty_note": (
            "Monthly composites with n_scenes_used < 2 should be "
            "interpreted with caution — a single scene may not be "
            "representative of the full month."
        ),
    }

    if aoi_mean_celsius is not None:
        metadata["aoi_mean_celsius"] = round(aoi_mean_celsius, 3)
        metadata["anomaly_note"] = (
            "This layer shows per-pixel departure from the AOI spatial mean "
            "for the same month (spatial anomaly, not temporal). "
            "Positive = warmer than local average."
        )

    if extra:
        metadata.update(extra)

    with sidecar_path.open("w", encoding="utf-8") as fh:
        json.dump(metadata, fh, indent=2)

    logger.info("Sidecar written: %s", sidecar_path)
    return sidecar_path


# ── Main processing function ──────────────────────────────────────────────────


def process_month(
    period: str,
    layers: list[str],
    config: dict[str, Any],
) -> dict[str, Path]:
    """
    Process one calendar month of Landsat LST for the configured AOI.

    Steps
    -----
    1. Search STAC for Landsat 8/9 C2 L2 scenes in the period.
    2. Stream ST_B10 and QA_PIXEL for the AOI window only.
    3. Apply QA cloud mask; log valid-pixel fraction.
    4. Convert DN → °C using the official USGS formula.
    5. Build monthly median composite (or 'mean' per config).
    6. Compute AOI spatial-mean anomaly.
    7. Write COG + JSON sidecar for each requested layer.

    Parameters
    ----------
    period : str
        Month to process (YYYY-MM).
    layers : list[str]
        Subset of ['lst', 'anom'].  'lst' must be computed before 'anom'.
    config : dict
        Loaded config.yaml.

    Returns
    -------
    dict mapping layer name → path of written COG.
    """
    stac_cfg     = _stac_cfg(config)
    endpoint     = stac_cfg.get("endpoint", "https://planetarycomputer.microsoft.com/api/stac/v1")
    collection   = stac_cfg.get("collections", {}).get("landsat", "landsat-c2-l2")
    max_cloud    = stac_cfg.get("max_cloud_cover", 70.0)
    method       = config.get("compositing", {}).get("method", "median")
    resolution_m = 30
    bbox_4326    = _aoi_bbox_4326(config)
    min_valid    = config.get("compositing", {}).get("min_valid_pixel_fraction", 0.3)

    # Ensure 'lst' is always computed when 'anom' is requested
    need_lst = "lst" in layers or "anom" in layers
    outputs: dict[str, Path] = {}

    # ── 1. STAC search ────────────────────────────────────────────────────────
    items = search_stac_scenes(period, bbox_4326, endpoint, collection, max_cloud)
    if len(items) == 0:
        return {}

    # ── 2. Load bands ─────────────────────────────────────────────────────────
    ds = load_bands(items, bbox_4326, resolution_m)
    if ds is None:
        logger.error("%s: band loading failed — skipping month.", period)
        return {}

    # ── 3. Cloud mask ─────────────────────────────────────────────────────────
    ds_masked, valid_fraction = apply_qa_cloud_mask(ds, CLOUD_QA_MASK)

    if valid_fraction < min_valid:
        logger.warning(
            "%s: low valid pixel fraction (%.1f%% < %.1f%% threshold). "
            "Composite written but flagged as potentially unreliable.",
            period, valid_fraction * 100, min_valid * 100,
        )

    # ── 4. DN → °C ────────────────────────────────────────────────────────────
    st_celsius = dn_to_celsius(ds_masked["ST_B10"])
    # Assign back so we carry rioxarray CRS/transform metadata through xarray
    ds_masked["ST_B10"] = st_celsius

    # ── 5. Monthly composite ──────────────────────────────────────────────────
    composite = monthly_composite(st_celsius, method=method)

    # Ensure rioxarray CRS is set
    try:
        import rioxarray  # noqa: F401
        composite = composite.rio.set_crs(CRS_ANALYSIS)
    except Exception:
        pass

    # ── 6. LST absolute layer ─────────────────────────────────────────────────
    if "lst" in layers or need_lst:
        logger.info("--- %s LST ---", period)
        lst_path = PROCESSED_DIR / f"{_output_stem('lst', period)}.tif"

        if lst_path.exists():
            logger.info("%s already exists — skipping (delete to reprocess).", lst_path.name)
            outputs["lst"] = lst_path
        else:
            try:
                write_cog(composite, lst_path)
                write_sidecar(
                    lst_path,
                    layer="lst",
                    period=period,
                    items=items,
                    valid_pixel_fraction=valid_fraction,
                    cloud_qa_mask_hex=hex(CLOUD_QA_MASK),
                    resolution_m=resolution_m,
                    bbox_4326=bbox_4326,
                    composite_method=method,
                    endpoint=endpoint,
                    collection=collection,
                )
                outputs["lst"] = lst_path
            except Exception as exc:
                logger.error("%s lst: failed — %s", period, exc, exc_info=True)

    # ── 7. AOI-mean anomaly layer ─────────────────────────────────────────────
    if "anom" in layers:
        logger.info("--- %s LST anomaly ---", period)
        anom_path = PROCESSED_DIR / f"{_output_stem('lst_anom', period)}.tif"

        if anom_path.exists():
            logger.info("%s already exists — skipping.", anom_path.name)
            outputs["anom"] = anom_path
        else:
            try:
                anomaly, aoi_mean = compute_aoi_anomaly(composite)
                try:
                    import rioxarray  # noqa: F401
                    anomaly = anomaly.rio.set_crs(CRS_ANALYSIS)
                except Exception:
                    pass

                write_cog(anomaly, anom_path)
                write_sidecar(
                    anom_path,
                    layer="lst_anom",
                    period=period,
                    items=items,
                    valid_pixel_fraction=valid_fraction,
                    cloud_qa_mask_hex=hex(CLOUD_QA_MASK),
                    resolution_m=resolution_m,
                    bbox_4326=bbox_4326,
                    composite_method=method,
                    endpoint=endpoint,
                    collection=collection,
                    aoi_mean_celsius=aoi_mean,
                )
                outputs["anom"] = anom_path
            except Exception as exc:
                logger.error("%s lst_anom: failed — %s", period, exc, exc_info=True)

    return outputs


# ── Optional GEE backend ──────────────────────────────────────────────────────


def _process_month_gee(
    period: str,
    layers: list[str],
    config: dict[str, Any],
) -> dict[str, Path]:
    """
    Google Earth Engine backend for process_month.

    Merges Landsat 8 and Landsat 9 C2 T1_L2 collections, applies a QA
    cloud mask using QA_PIXEL bits, converts ST_B10 DN to °C, computes a
    monthly median composite, and downloads it via the GEE Thumbnail API.

    Limitations
    -----------
    * Thumbnail API is suitable for small AOIs (< ~50 km²).
      The Palmeral AOI at 30 m is ~20 × 35 km → ~200 × 330 pixels —
      within the API limit.
    * GEE's L2 collection may differ slightly from the STAC pipeline in
      cloud-masking confidence levels.
    * GEE authentication must be initialised (earthengine authenticate).

    Requires
    --------
    pip install 'observatorio-palmeral[gee]' requests
    """
    try:
        import ee
        import requests
    except ImportError as exc:
        raise ImportError(
            "earthengine-api and requests are required for the GEE backend. "
            "Install with: pip install 'observatorio-palmeral[gee]' requests"
        ) from exc

    gee_cfg   = config.get("sources", {}).get("gee", {})
    project   = gee_cfg.get("project") or __import__("os").environ.get("GEE_PROJECT")
    coll_l8   = gee_cfg.get("collections", {}).get("landsat8", "LANDSAT/LC08/C02/T1_L2")
    coll_l9   = gee_cfg.get("collections", {}).get("landsat9", "LANDSAT/LC09/C02/T1_L2")
    method    = config.get("compositing", {}).get("method", "median")
    bbox_4326 = _aoi_bbox_4326(config)

    if not project:
        raise ValueError(
            "GEE project not set. "
            "Set sources.gee.project in config.yaml or export GEE_PROJECT=<id>."
        )

    logger.info("Initialising GEE (project: %s) …", project)
    ee.Initialize(project=project)

    start_date, end_date = _period_daterange(period)
    lon_min, lat_min, lon_max, lat_max = bbox_4326
    aoi = ee.Geometry.BBox(lon_min, lat_min, lon_max, lat_max)

    def _apply_scale_and_mask(image: Any) -> Any:
        """Convert ST_B10 DN to °C and apply QA cloud mask."""
        qa = image.select("QA_PIXEL")
        # Cloud (bit 3) and cloud shadow (bit 4) must be 0; fill (bit 0) must be 0
        cloud_mask = (
            qa.bitwiseAnd(1 << _QA_CLOUD_BIT).eq(0)
            .And(qa.bitwiseAnd(1 << _QA_CLOUD_SHADOW_BIT).eq(0))
            .And(qa.bitwiseAnd(1 << _QA_FILL_BIT).eq(0))
        )
        st_k = image.select("ST_B10").multiply(ST_SCALE).add(ST_OFFSET)
        st_c = st_k.add(K_TO_C).rename("LST_C")
        return image.addBands(st_c).updateMask(cloud_mask)

    l8 = (
        ee.ImageCollection(coll_l8)
        .filterBounds(aoi)
        .filterDate(start_date, end_date)
        .map(_apply_scale_and_mask)
        .select("LST_C")
    )
    l9 = (
        ee.ImageCollection(coll_l9)
        .filterBounds(aoi)
        .filterDate(start_date, end_date)
        .map(_apply_scale_and_mask)
        .select("LST_C")
    )
    combined = l8.merge(l9)

    n_images = combined.size().getInfo()
    logger.info("GEE: %d image(s) in merged L8+L9 collection for %s.", n_images, period)
    if n_images == 0:
        logger.warning("%s: no GEE images found.", period)
        return {}

    composite_img = (
        combined.median() if method == "median" else combined.mean()
    ).clip(aoi)

    outputs: dict[str, Path] = {}

    def _download_and_write(ee_image: Any, variable: str) -> Path | None:
        stem = _output_stem(variable, period)
        cog_path = PROCESSED_DIR / f"{stem}.tif"
        if cog_path.exists():
            logger.info("%s already exists — skipping.", cog_path.name)
            return cog_path
        try:
            url = ee_image.getDownloadURL({
                "scale": 30,
                "crs": CRS_ANALYSIS,
                "region": aoi,
                "format": "GEO_TIFF",
            })
            resp = requests.get(url, timeout=300)
            resp.raise_for_status()
            with tempfile.NamedTemporaryFile(suffix=".tif", delete=False) as raw:
                raw.write(resp.content)
                raw_path = Path(raw.name)
            try:
                import rioxarray
                da = rioxarray.open_rasterio(raw_path).squeeze("band", drop=True)
                da = da.rio.set_crs(CRS_ANALYSIS)
                write_cog(da, cog_path)
            finally:
                raw_path.unlink(missing_ok=True)
            # Minimal sidecar for GEE outputs
            meta = {
                "product_id": stem, "layer": variable, "period": period,
                "source": "gee-export", "n_scenes": n_images,
                "composite_method": method, "crs": CRS_ANALYSIS,
                "aoi_bbox_4326": list(bbox_4326), "nodata_value": _COG_NODATA,
                "output_path": str(cog_path.relative_to(_ROOT)),
                "computed_at": datetime.now(timezone.utc).isoformat(),
                "pipeline_version": "0.1.0-prototype",
            }
            with cog_path.with_suffix(".json").open("w") as fh:
                json.dump(meta, fh, indent=2)
            return cog_path
        except Exception as exc:
            logger.error("GEE %s %s: %s", variable, period, exc, exc_info=True)
            return None

    if "lst" in layers or "anom" in layers:
        path = _download_and_write(composite_img, "lst")
        if path:
            outputs["lst"] = path

    if "anom" in layers and "lst" in outputs:
        try:
            import rioxarray
            lst_da = rioxarray.open_rasterio(outputs["lst"]).squeeze("band", drop=True)
            anomaly, aoi_mean = compute_aoi_anomaly(lst_da)
            anomaly = anomaly.rio.set_crs(CRS_ANALYSIS)
            anom_path = PROCESSED_DIR / f"{_output_stem('lst_anom', period)}.tif"
            write_cog(anomaly, anom_path)
            meta = {
                "product_id": anom_path.stem, "layer": "lst_anom",
                "period": period, "source": "gee-export",
                "aoi_mean_celsius": round(aoi_mean, 3),
                "output_path": str(anom_path.relative_to(_ROOT)),
                "computed_at": datetime.now(timezone.utc).isoformat(),
            }
            with anom_path.with_suffix(".json").open("w") as fh:
                json.dump(meta, fh, indent=2)
            outputs["anom"] = anom_path
        except Exception as exc:
            logger.error("GEE anom %s: %s", period, exc, exc_info=True)

    return outputs


# ── Month iteration / orchestration ──────────────────────────────────────────


def run(
    start: str,
    end: str,
    layers: list[str],
    config: dict[str, Any],
) -> dict[str, dict[str, Path]]:
    """
    Process a range of months and return all output paths.

    Parameters
    ----------
    start, end : str
        YYYY-MM start and end months (inclusive).
    layers : list[str]
        Layers to produce per month ('lst', 'anom', or both).
    config : dict
        Loaded config.yaml content.

    Returns
    -------
    Nested dict {period → {layer → cog_path}}.
    """
    use_gee   = config.get("sources", {}).get("use_gee", False)
    processor = _process_month_gee if use_gee else process_month

    months = _iter_months(start, end)
    logger.info(
        "Landsat LST pipeline: %d month(s) [%s → %s] | layers: %s | backend: %s",
        len(months), start, end, layers, "GEE" if use_gee else "STAC",
    )

    results: dict[str, dict[str, Path]] = {}
    for period in months:
        logger.info("====== %s ======", period)
        results[period] = processor(period, layers, config)

    n_ok       = sum(len(v) for v in results.values())
    n_expected = len(months) * len(layers)
    logger.info(
        "Done. %d/%d layer-months produced successfully.",
        n_ok, n_expected,
    )
    return results


# ── CLI ───────────────────────────────────────────────────────────────────────


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m palmeral.ingest.landsat_lst",
        description=(
            "Build monthly Landsat 8/9 Land Surface Temperature composites "
            "for the Palmeral de Elche AOI."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
examples:
  # Both layers, single month
  python -m palmeral.ingest.landsat_lst --start 2024-07 --end 2024-07

  # Only absolute LST, full year
  python -m palmeral.ingest.landsat_lst --start 2024-01 --end 2024-12 --layer lst

  # Use GEE backend
  python -m palmeral.ingest.landsat_lst --start 2024-07 --gee -v

outputs (per month):
  data/processed/lst/lst_l89_monthly_{YYYY-MM}_composite.tif   (°C, COG EPSG:25830)
  data/processed/lst/lst_l89_monthly_{YYYY-MM}_composite.json  (metadata sidecar)
  data/processed/lst/lst_anom_l89_monthly_{YYYY-MM}_composite.tif  (spatial anomaly)
  data/processed/lst/lst_anom_l89_monthly_{YYYY-MM}_composite.json

caveats:
  ST resolution: Landsat TIRS is ~100 m resampled to 30 m.
  Revisit: combined L8+L9 ~8-day; expect 2-4 cloud-free scenes/month.
  Check n_scenes_used in the JSON sidecar — single-scene months are flagged.
""",
    )
    parser.add_argument(
        "--start", required=True, metavar="YYYY-MM",
        help="First month to process (inclusive).",
    )
    parser.add_argument(
        "--end", default=None, metavar="YYYY-MM",
        help="Last month to process (inclusive). Defaults to --start.",
    )
    parser.add_argument(
        "--layer",
        nargs="+",
        choices=ALL_LAYERS + ["all"],
        default=["all"],
        metavar="LAYER",
        help=(
            f"Layer(s) to produce. 'all' = {ALL_LAYERS}. "
            "Note: 'anom' requires the 'lst' composite even if not listed."
        ),
    )
    parser.add_argument(
        "--config", type=Path, default=None, metavar="PATH",
        help="Path to config YAML (default: config/config.yaml).",
    )
    parser.add_argument(
        "--gee", action="store_true",
        help="Use the GEE backend (overrides sources.use_gee in config).",
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true",
        help="Enable DEBUG-level logging.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    """CLI entry point: python -m palmeral.ingest.landsat_lst [options]."""
    args = _parse_args(argv)

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    config = _load_config(args.config)

    if args.gee:
        config.setdefault("sources", {})["use_gee"] = True

    layers = ALL_LAYERS if "all" in args.layer else args.layer
    end    = args.end or args.start

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    run(start=args.start, end=end, layers=layers, config=config)


if __name__ == "__main__":
    main()
