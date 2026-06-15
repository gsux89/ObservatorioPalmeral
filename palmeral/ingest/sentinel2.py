"""
palmeral.ingest.sentinel2
=========================
Fetch Sentinel-2 L2A imagery, apply cloud masking, and compute monthly median
composites of NDVI, EVI, NDMI, and NDRE for the Palmeral de Elche AOI.

Data flow
---------
STAC catalogue (remote COGs, AOI window only)
    → cloud-masked xarray Dataset (in memory)
    → per-index monthly median composite (xarray DataArray, EPSG:25830)
    → COG on disk  (data/processed/{index}/{name}.tif)
    → JSON sidecar (data/processed/{index}/{name}.json)

No full Sentinel-2 scenes are downloaded.  Only the pixels within the AOI
bounding box are read from the remote COGs via HTTP range requests.

Supported STAC endpoints
------------------------
* Element84 Earth Search v1  https://earth-search.aws.element84.com/v1
  collection: sentinel-2-l2a
* Microsoft Planetary Computer  https://planetarycomputer.microsoft.com/api/stac/v1
  collection: sentinel-2-l2a  (unsigned, no auth needed for this collection)

Configure via config/config.yaml:
  sources.use_stac: true
  sources.stac.endpoint: <url>
  sources.stac.collections.sentinel2: sentinel-2-l2a

Optional GEE backend
--------------------
Set sources.use_gee: true to use Google Earth Engine instead of STAC.
Requires earthengine-api and an initialised EE project (GEE_PROJECT env var).
Install with: pip install 'observatorio-palmeral[gee]'

CLI usage
---------
    # All indices, single month
    python -m palmeral.ingest.sentinel2 --start 2024-06 --end 2024-06

    # Specific indices, range
    python -m palmeral.ingest.sentinel2 --start 2024-01 --end 2024-12 \\
        --index ndvi evi

    # Override config file
    python -m palmeral.ingest.sentinel2 --start 2024-06 \\
        --config config/config.local.yaml

    # Use GEE backend
    python -m palmeral.ingest.sentinel2 --start 2024-06 --gee

Output files (per index per month)
-----------------------------------
    data/processed/ndvi/ndvi_s2_monthly_2024-06_composite.tif   ← COG EPSG:25830
    data/processed/ndvi/ndvi_s2_monthly_2024-06_composite.json  ← metadata sidecar

Uncertainty note
----------------
Output composites are estimates derived from cloud-masked satellite imagery.
Cloud-shadow masking is imperfect; residual contamination is possible,
especially in winter months.  Inspect the ``valid_pixel_fraction`` field in
the JSON sidecar before using composites with values below ~0.60.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import tempfile
from calendar import monthrange
from datetime import date, datetime, timezone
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
PROCESSED_DIR = _ROOT / "data" / "processed"

# ── Constants ─────────────────────────────────────────────────────────────────

CRS_ANALYSIS = "EPSG:25830"
CRS_WEB = "EPSG:4326"

# Sentinel-2 L2A reflectance scale factor (DN → [0, 1])
S2_SCALE = 10_000.0

# Band asset names on Element84 Earth Search v1 and Planetary Computer.
# If your catalogue uses different names, edit here or add to config.
BAND_ALIASES: dict[str, list[str]] = {
    "B02": ["B02", "blue"],
    "B03": ["B03", "green"],
    "B04": ["B04", "red"],
    "B05": ["B05", "rededge"],
    "B07": ["B07", "rededge3"],
    "B08": ["B08", "nir"],
    "B11": ["B11", "swir16"],
    "SCL": ["SCL", "scl"],
}

# SCL values considered cloud-free.
#   4 = Vegetation  5 = Non-Vegetated  6 = Water
# Optional extension: add 7 (Unclassified) and 11 (Snow/Ice) for winter.
CLEAR_SCL_VALUES: frozenset[int] = frozenset({4, 5, 6})

# Maximum reflectance value accepted as valid (rejects saturated pixels > 1.5)
MAX_REFLECTANCE = 1.5

# Spectral bands required per index
INDEX_BANDS: dict[str, list[str]] = {
    "ndvi": ["B04", "B08"],
    "evi":  ["B02", "B04", "B08"],
    "ndmi": ["B08", "B11"],
    "ndre": ["B05", "B08"],
    "ndwi": ["B03", "B08"],
}

ALL_INDICES = list(INDEX_BANDS.keys())

# COG write profile (GTiff-compatible; overviews added before copy)
_COG_PROFILE: dict[str, Any] = {
    "driver":     "GTiff",
    "dtype":      "float32",
    "compress":   "deflate",
    "predictor":  3,       # horizontal differencing for float data
    "tiled":      True,
    "blockxsize": 512,
    "blockysize": 512,
    "interleave": "band",
}

_COG_NODATA = -9_999.0

# ── Config ────────────────────────────────────────────────────────────────────


def _load_config(path: Path | None = None) -> dict[str, Any]:
    cfg_path = path or CONFIG_FILE
    if not cfg_path.exists():
        logger.warning("Config not found at %s; using defaults.", cfg_path)
        return {}
    with cfg_path.open() as fh:
        return yaml.safe_load(fh) or {}


def _aoi_bbox_4326(cfg: dict) -> tuple[float, float, float, float]:
    """Return AOI bounding box as (lon_min, lat_min, lon_max, lat_max) in WGS-84."""
    bbox = cfg.get("aoi", {}).get("bbox", [-0.720, 38.255, -0.670, 38.280])
    return tuple(bbox)  # type: ignore[return-value]


def _aoi_bbox_25830(cfg: dict) -> tuple[float, float, float, float]:
    """Return AOI bbox in EPSG:25830 for rasterio transform calculations."""
    bbox_4326 = _aoi_bbox_4326(cfg)
    tf = Transformer.from_crs(CRS_WEB, CRS_ANALYSIS, always_xy=True)
    x_min, y_min = tf.transform(bbox_4326[0], bbox_4326[1])
    x_max, y_max = tf.transform(bbox_4326[2], bbox_4326[3])
    return x_min, y_min, x_max, y_max


def _stac_cfg(cfg: dict) -> dict:
    return cfg.get("sources", {}).get("stac", {})


def _period_daterange(period: str) -> tuple[str, str]:
    """
    Return (start_date, end_date) strings for a YYYY-MM period.

    Example: '2024-06' → ('2024-06-01', '2024-06-30')
    """
    year, month = int(period[:4]), int(period[5:7])
    last_day = monthrange(year, month)[1]
    return f"{period}-01", f"{period}-{last_day:02d}"


def _output_stem(index: str, period: str) -> str:
    """Build the filename stem following the project naming convention."""
    return f"{index}_s2_monthly_{period}_composite"


# ── STAC search ───────────────────────────────────────────────────────────────


def search_stac_scenes(
    period: str,
    bbox_4326: tuple[float, float, float, float],
    endpoint: str,
    collection: str,
    max_cloud_cover: float = 70.0,
) -> Any:  # pystac.ItemCollection
    """
    Search a STAC catalogue for Sentinel-2 L2A scenes covering the AOI in
    a given month.

    Parameters
    ----------
    period : str
        Month in YYYY-MM format.
    bbox_4326 : tuple
        (lon_min, lat_min, lon_max, lat_max) in WGS-84.
    endpoint : str
        STAC API root URL.
    collection : str
        STAC collection ID, e.g. 'sentinel-2-l2a'.
    max_cloud_cover : float
        Maximum scene-level cloud cover percentage to include (0–100).

    Returns
    -------
    pystac.ItemCollection
        Matching items sorted by datetime ascending.  May be empty.
    """
    try:
        from pystac_client import Client as StacClient
    except ImportError:
        raise ImportError("pystac-client is required. Install with: pip install pystac-client")

    start_date, end_date = _period_daterange(period)
    logger.info(
        "STAC search: %s | %s → %s | cloud ≤ %.0f%%",
        collection, start_date, end_date, max_cloud_cover,
    )

    client = StacClient.open(endpoint)
    search = client.search(
        collections=[collection],
        bbox=list(bbox_4326),
        datetime=f"{start_date}/{end_date}",
        query={"eo:cloud_cover": {"lte": max_cloud_cover}},
        max_items=500,
    )

    items = search.item_collection()
    logger.info("Found %d scenes (cloud ≤ %.0f%%).", len(items), max_cloud_cover)
    return items


# ── Band loading ─────────────────────────────────────────────────────────────


def _resolve_band_names(
    bands: list[str],
    item_asset_keys: set[str],
) -> dict[str, str]:
    """
    Map canonical band names (e.g. 'B08') to the asset names present in
    the STAC item.  Tries BAND_ALIASES in order; raises if unresolvable.

    Returns
    -------
    dict mapping canonical name → resolved asset name
    """
    resolved: dict[str, str] = {}
    for band in bands:
        found = None
        for alias in BAND_ALIASES.get(band, [band]):
            if alias in item_asset_keys:
                found = alias
                break
        if found is None:
            raise KeyError(
                f"Band '{band}' not found in STAC item assets. "
                f"Available assets: {sorted(item_asset_keys)}. "
                f"Check BAND_ALIASES in sentinel2.py or update your STAC endpoint."
            )
        resolved[band] = found
    return resolved


def load_bands(
    items: Any,  # pystac.ItemCollection
    spectral_bands: list[str],
    bbox_4326: tuple[float, float, float, float],
    resolution_m: int = 10,
) -> Any:  # xr.Dataset | None
    """
    Stream band data from STAC COGs into an xarray Dataset clipped to the AOI.

    Only the pixels within ``bbox_4326`` are read from the remote COGs via HTTP
    range requests — no full scene is downloaded.

    The dataset is returned in EPSG:25830 at ``resolution_m`` metres.
    All spectral bands are scaled to [0, 1] reflectance.  SCL values are
    kept as integers.

    Parameters
    ----------
    items : pystac.ItemCollection
        Result of search_stac_scenes.
    spectral_bands : list[str]
        Canonical band names to load (e.g. ['B04', 'B08']).
        SCL is always appended automatically.
    bbox_4326 : tuple
        AOI bounding box in WGS-84.
    resolution_m : int
        Output resolution in metres (default 10).

    Returns
    -------
    xr.Dataset or None
        Dataset with dimensions (time, y, x) and one variable per band,
        plus 'SCL'.  Returns None if loading fails.
    """
    try:
        import odc.stac
    except ImportError:
        raise ImportError("odc-stac is required. Install with: pip install odc-stac")

    if len(items) == 0:
        logger.warning("No items to load.")
        return None

    # Resolve asset names from first item
    first_item = list(items)[0]
    asset_keys = set(first_item.assets.keys())
    all_bands = spectral_bands + ["SCL"]

    try:
        resolved = _resolve_band_names(all_bands, asset_keys)
    except KeyError as exc:
        logger.error("Band resolution failed: %s", exc)
        return None

    load_bands_list = [resolved[b] for b in all_bands]

    logger.info(
        "Loading %d band(s) at %d m over bbox %s …",
        len(load_bands_list), resolution_m, bbox_4326,
    )

    try:
        ds = odc.stac.load(
            items,
            bands=load_bands_list,
            crs=CRS_ANALYSIS,
            resolution=resolution_m,
            bbox=list(bbox_4326),
            groupby="solar_day",
            resampling={
                resolved["SCL"]: "nearest",
                **{resolved[b]: "bilinear" for b in spectral_bands},
            },
            chunks={"time": 1, "y": 1024, "x": 1024},
        )
    except Exception as exc:
        logger.error("odc.stac.load failed: %s", exc)
        return None

    # Rename assets back to canonical band names for downstream use
    name_map = {v: k for k, v in resolved.items()}
    ds = ds.rename_vars(name_map)

    # Scale spectral bands to [0, 1] reflectance; keep SCL as-is
    for band in spectral_bands:
        if band in ds:
            da = ds[band].astype("float32") / S2_SCALE
            # Clamp: 0 = nodata (no-data), > MAX_REFLECTANCE = saturated
            ds[band] = da.where((da >= 0.0) & (da <= MAX_REFLECTANCE))

    logger.info(
        "Loaded dataset: %d time steps, shape (y=%d, x=%d).",
        ds.dims.get("time", 0),
        ds.dims.get("y", 0),
        ds.dims.get("x", 0),
    )
    return ds


# ── Cloud masking ─────────────────────────────────────────────────────────────


def apply_cloud_mask(
    ds: Any,  # xr.Dataset
    clear_values: frozenset[int] = CLEAR_SCL_VALUES,
) -> tuple[Any, float]:
    """
    Mask pixels where SCL is not in ``clear_values``.

    Modifies spectral bands in-place (sets masked pixels to NaN).
    SCL variable is retained for diagnostics.

    Parameters
    ----------
    ds : xr.Dataset
        Dataset returned by load_bands.
    clear_values : frozenset[int]
        SCL class values considered cloud-free (default: 4, 5, 6).

    Returns
    -------
    (masked_ds, valid_pixel_fraction)
        The fraction is computed over the entire time stack.
    """
    import xarray as xr

    scl = ds["SCL"]

    # Build a boolean mask: True where pixel is clear
    clear_mask = xr.zeros_like(scl, dtype=bool)
    for val in clear_values:
        clear_mask = clear_mask | (scl == val)

    # Count valid pixels across full time stack for the metadata sidecar
    n_total = int(clear_mask.size)
    n_valid = int(clear_mask.sum().values)
    valid_fraction = n_valid / n_total if n_total > 0 else 0.0

    logger.info(
        "Cloud mask: %.1f%% valid pixels (SCL classes %s).",
        valid_fraction * 100,
        sorted(clear_values),
    )

    # Apply mask to all spectral bands (NaN where cloudy)
    spectral_vars = [v for v in ds.data_vars if v != "SCL"]
    masked_ds = ds.copy()
    for var in spectral_vars:
        masked_ds[var] = ds[var].where(clear_mask)

    return masked_ds, valid_fraction


# ── Index computation ─────────────────────────────────────────────────────────


def _safe_ratio(
    numerator: Any,  # xr.DataArray | np.ndarray | float
    denominator: Any,  # xr.DataArray | np.ndarray | float
) -> Any:  # same type as inputs
    """
    Compute numerator/denominator without dividing by zero.

    Pixels where denominator == 0 are set to NaN.  Works with xarray
    DataArrays, numpy arrays, and Python scalars.  The two-step safe-denom
    pattern avoids both ZeroDivisionError (scalars) and numpy runtime
    warnings (arrays).
    """
    # Replace exact zeros with 1 to prevent any division-by-zero path,
    # then overwrite those positions with NaN afterwards.
    safe_denom = np.where(denominator == 0, 1, denominator)
    result = numerator / safe_denom
    return np.where(denominator == 0, np.nan, result)


def _compute_ndvi(ds: Any) -> Any:
    """
    NDVI = (B08 - B04) / (B08 + B04)

    Normalized Difference Vegetation Index.  Range: [-1, 1].
    Typical healthy vegetation: 0.3–0.9.  Dense palm canopy: 0.5–0.85.
    """
    b08, b04 = ds["B08"], ds["B04"]
    return _safe_ratio(b08 - b04, b08 + b04).clip(-1.0, 1.0)


def _compute_evi(ds: Any) -> Any:
    """
    EVI = 2.5 × (B08 - B04) / (B08 + 6×B04 - 7.5×B02 + 1)

    Enhanced Vegetation Index.  Less susceptible to soil and atmospheric
    effects than NDVI; better for dense canopies.  Range: roughly [-1, 1],
    typical values 0.2–0.7.

    Coefficients follow the standard MODIS EVI formulation (Huete et al. 2002).
    Reflectance must be in [0, 1] (already applied by load_bands).
    """
    b08, b04, b02 = ds["B08"], ds["B04"], ds["B02"]
    denom = b08 + 6.0 * b04 - 7.5 * b02 + 1.0
    return (2.5 * _safe_ratio(b08 - b04, denom)).clip(-1.0, 1.0)


def _compute_ndmi(ds: Any) -> Any:
    """
    NDMI = (B08 - B11) / (B08 + B11)

    Normalized Difference Moisture Index (also called NDWI by some authors,
    not to be confused with the McFeeters NDWI for water bodies).
    Sensitive to vegetation water content.  Range: [-1, 1].
    Stressed / dry vegetation: negative or low positive values.

    B11 is native 20 m; upsampled to 10 m by load_bands via bilinear
    interpolation.
    """
    b08, b11 = ds["B08"], ds["B11"]
    return _safe_ratio(b08 - b11, b08 + b11).clip(-1.0, 1.0)


def _compute_ndre(ds: Any) -> Any:
    """
    NDRE = (B08 - B05) / (B08 + B05)

    Normalized Difference Red Edge (also called Red-Edge NDVI).
    Uses the 705 nm red-edge band (B05) which is highly sensitive to
    chlorophyll content — more so than the standard red band.  This makes
    NDRE particularly useful for detecting early stress in dense canopies
    such as the Palmeral, where NDVI may saturate.  Range: [-1, 1].

    B05 is native 20 m; upsampled to 10 m by load_bands.
    """
    b08, b05 = ds["B08"], ds["B05"]
    return _safe_ratio(b08 - b05, b08 + b05).clip(-1.0, 1.0)


def _compute_ndwi(ds: Any) -> Any:
    """
    NDWI = (B03 - B08) / (B03 + B08)   McFeeters (1996)

    Normalized Difference Water Index.  Originally designed for water-body
    detection but widely used as a vegetation water-stress indicator when
    applied to vegetated areas: negative NDWI signals that the canopy
    has more NIR reflectance than green, typical of moisture stress.
    Range: [-1, 1].  Stressed / dry canopy: increasingly negative values.

    IEH proxy for the Palmeral monitoring pipeline.
    """
    b03, b08 = ds["B03"], ds["B08"]
    return _safe_ratio(b03 - b08, b03 + b08).clip(-1.0, 1.0)


_INDEX_FUNCS = {
    "ndvi": _compute_ndvi,
    "evi":  _compute_evi,
    "ndmi": _compute_ndmi,
    "ndre": _compute_ndre,
    "ndwi": _compute_ndwi,
}


def compute_index(ds: Any, index_name: str) -> Any:
    """
    Compute a spectral index over all time steps in the dataset.

    Parameters
    ----------
    ds : xr.Dataset
        Cloud-masked dataset from apply_cloud_mask.
    index_name : str
        One of 'ndvi', 'evi', 'ndmi', 'ndre'.

    Returns
    -------
    xr.DataArray with dimensions (time, y, x).
    """
    if index_name not in _INDEX_FUNCS:
        raise ValueError(
            f"Unknown index '{index_name}'. Supported: {sorted(_INDEX_FUNCS)}"
        )
    return _INDEX_FUNCS[index_name](ds)


# ── Composite ─────────────────────────────────────────────────────────────────


def monthly_composite(
    da: Any,  # xr.DataArray  (time, y, x)
    method: str = "median",
) -> Any:  # xr.DataArray  (y, x)
    """
    Collapse the time dimension to produce a monthly composite.

    NaN pixels (cloud-masked or nodata) are ignored by the reduction.
    Pixels where all time steps are NaN remain NaN in the output.

    Parameters
    ----------
    da : xr.DataArray
        Dimensions: (time, y, x).
    method : str
        'median' (default) or 'mean'.

    Returns
    -------
    xr.DataArray with dimensions (y, x).
    """
    if da.dims[0] != "time":
        raise ValueError(f"Expected first dimension 'time', got '{da.dims[0]}'.")

    logger.info(
        "Computing %s composite over %d time step(s) …",
        method, da.sizes["time"],
    )

    if method == "median":
        composite = da.median(dim="time", skipna=True, keep_attrs=True)
    elif method == "mean":
        composite = da.mean(dim="time", skipna=True, keep_attrs=True)
    else:
        raise ValueError(f"Unknown composite method '{method}'. Use 'median' or 'mean'.")

    # Compute now (triggers Dask graph if chunks were used)
    return composite.compute()


# ── COG writing ───────────────────────────────────────────────────────────────


def write_cog(
    da: Any,  # xr.DataArray  (y, x)
    output_path: Path,
    nodata: float = _COG_NODATA,
) -> None:
    """
    Write a 2-D DataArray as a Cloud-Optimised GeoTIFF with internal overviews.

    The CRS and geotransform are read from the DataArray's rioxarray metadata.
    NaN values are replaced with ``nodata`` before writing.

    Parameters
    ----------
    da : xr.DataArray
        Must have spatial dimensions (y, x) and .rio.crs / .rio.transform().
    output_path : Path
        Destination .tif file.  Parent directory is created if absent.
    nodata : float
        Nodata fill value written into the COG header.
    """
    try:
        import rioxarray  # noqa: F401 — ensures .rio accessor is available
    except ImportError:
        raise ImportError("rioxarray is required. Install with: pip install rioxarray")

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Replace NaN with nodata value
    data = np.where(np.isnan(da.values), nodata, da.values).astype("float32")

    transform = da.rio.transform()
    crs = da.rio.crs or CRS.from_epsg(25830)
    height, width = data.shape

    profile = _COG_PROFILE.copy()
    profile.update(
        height=height,
        width=width,
        count=1,
        crs=crs,
        transform=transform,
        nodata=nodata,
    )

    # Write to a temporary GeoTIFF, build overviews, then copy as COG
    with tempfile.NamedTemporaryFile(suffix=".tif", delete=False) as tmp:
        tmp_path = Path(tmp.name)

    try:
        with rasterio.open(tmp_path, "w", **profile) as dst:
            dst.write(data, 1)
            overview_levels = [2, 4, 8, 16, 32]
            dst.build_overviews(overview_levels, Resampling.average)
            dst.update_tags(ns="rio_overview", resampling="average")

        with rasterio.open(tmp_path) as src:
            rio_shutil.copy(
                src,
                str(output_path),
                copy_src_overviews=True,
                compress="deflate",
                predictor=3,
                tiled=True,
                blockxsize=512,
                blockysize=512,
                driver="GTiff",
            )

        logger.info("COG written: %s  (%.1f KB)", output_path, output_path.stat().st_size / 1024)

    finally:
        tmp_path.unlink(missing_ok=True)


# ── Metadata sidecar ──────────────────────────────────────────────────────────


def write_sidecar(
    output_path: Path,
    *,
    index_name: str,
    period: str,
    items: Any,  # pystac.ItemCollection
    valid_pixel_fraction: float,
    cloud_threshold_pct: float,
    resolution_m: int,
    bbox_4326: tuple,
    composite_method: str,
    endpoint: str,
    collection: str,
) -> Path:
    """
    Write a JSON metadata sidecar alongside the COG.

    The sidecar records the full provenance of the composite: which scenes were
    used, their dates and cloud cover, the processing parameters, and the
    data quality indicator (valid_pixel_fraction).

    Returns the path of the written sidecar.
    """
    sidecar_path = output_path.with_suffix(".json")

    scene_ids = [item.id for item in items]
    scene_dates = sorted(
        {item.datetime.strftime("%Y-%m-%d") for item in items if item.datetime}
    )
    scene_clouds = [
        round(item.properties.get("eo:cloud_cover", -1.0), 1)
        for item in items
    ]

    metadata = {
        "product_id": output_path.stem,
        "index": index_name,
        "period": period,
        "source": "sentinel2-l2a",
        "stac_endpoint": endpoint,
        "stac_collection": collection,
        "n_scenes": len(scene_ids),
        "scene_ids": scene_ids,
        "scene_dates": scene_dates,
        "scene_cloud_cover_pct": scene_clouds,
        "cloud_filter_threshold_pct": cloud_threshold_pct,
        "clear_scl_values": sorted(CLEAR_SCL_VALUES),
        "valid_pixel_fraction": round(valid_pixel_fraction, 4),
        "composite_method": composite_method,
        "crs": CRS_ANALYSIS,
        "resolution_m": resolution_m,
        "aoi_bbox_4326": list(bbox_4326),
        "nodata_value": _COG_NODATA,
        "output_path": str(output_path.relative_to(_ROOT)),
        "computed_at": datetime.now(timezone.utc).isoformat(),
        "pipeline_version": "0.1.0-prototype",
        "uncertainty_note": (
            "valid_pixel_fraction < 0.60 indicates high cloud contamination. "
            "Values from such composites should be interpreted with caution."
        ),
    }

    with sidecar_path.open("w", encoding="utf-8") as fh:
        json.dump(metadata, fh, indent=2)

    logger.info("Sidecar written: %s", sidecar_path)
    return sidecar_path


# ── Main processing function ──────────────────────────────────────────────────


def process_month(
    period: str,
    indices: list[str],
    config: dict[str, Any],
) -> dict[str, Path]:
    """
    Process one calendar month: search → load → mask → composite → write.

    This is the main orchestration function.  For each requested index it:
    1. Searches the STAC catalogue for Sentinel-2 scenes over the AOI.
    2. Streams only the AOI window from the remote COGs via odc-stac.
    3. Applies the SCL cloud mask.
    4. Computes the spectral index over each cloud-free pixel.
    5. Collapses to a monthly median composite.
    6. Reprojects to EPSG:25830 and writes as COG.
    7. Writes a JSON metadata sidecar.

    Parameters
    ----------
    period : str
        Month to process in YYYY-MM format.
    indices : list[str]
        Spectral indices to compute (subset of ALL_INDICES).
    config : dict
        Loaded config.yaml content.

    Returns
    -------
    dict mapping index name → path of written COG (only for successful outputs).
    An empty dict means no scenes were found or all failed.
    """
    stac_cfg = _stac_cfg(config)
    endpoint = stac_cfg.get("endpoint", "https://earth-search.aws.element84.com/v1")
    collection = stac_cfg.get("collections", {}).get("sentinel2", "sentinel-2-l2a")
    max_cloud = stac_cfg.get("max_cloud_cover", 70.0)
    composite_method = config.get("compositing", {}).get("method", "median")
    resolution_m = 10  # fixed at 10 m; configurable if needed

    bbox_4326 = _aoi_bbox_4326(config)

    # ── 1. STAC search ────────────────────────────────────────────────────────
    items = search_stac_scenes(period, bbox_4326, endpoint, collection, max_cloud)
    if len(items) == 0:
        logger.warning(
            "%s: no scenes found (cloud ≤ %.0f%%). "
            "Try raising stac.max_cloud_cover in config or check the endpoint.",
            period, max_cloud,
        )
        return {}

    # ── 2. Determine which bands we need across all requested indices ─────────
    needed_bands: set[str] = set()
    for idx in indices:
        needed_bands.update(INDEX_BANDS[idx])
    needed_bands_list = sorted(needed_bands)

    # ── 3. Load bands (AOI window only, EPSG:25830) ───────────────────────────
    ds = load_bands(items, needed_bands_list, bbox_4326, resolution_m)
    if ds is None:
        logger.error("%s: band loading failed — skipping month.", period)
        return {}

    # ── 4. Cloud mask (once, shared across all indices) ───────────────────────
    ds_masked, valid_fraction = apply_cloud_mask(ds, CLEAR_SCL_VALUES)

    min_valid = config.get("compositing", {}).get("min_valid_pixel_fraction", 0.3)
    if valid_fraction < min_valid:
        logger.warning(
            "%s: very low valid pixel fraction (%.1f%% < %.1f%% threshold). "
            "Composite will be written but flagged as unreliable.",
            period, valid_fraction * 100, min_valid * 100,
        )

    # ── 5–7. Per-index: compute → composite → write ───────────────────────────
    outputs: dict[str, Path] = {}

    for idx in indices:
        logger.info("--- %s %s ---", period, idx.upper())
        out_dir = PROCESSED_DIR / idx
        out_dir.mkdir(parents=True, exist_ok=True)
        stem = _output_stem(idx, period)
        cog_path = out_dir / f"{stem}.tif"

        if cog_path.exists():
            logger.info("%s already exists — skipping (delete to reprocess).", cog_path.name)
            outputs[idx] = cog_path
            continue

        try:
            # Compute the index for all time steps
            index_da = compute_index(ds_masked, idx)

            # Monthly composite
            composite = monthly_composite(index_da, method=composite_method)

            # Ensure rioxarray CRS is set correctly
            try:
                import rioxarray  # noqa: F401
                composite = composite.rio.set_crs(CRS_ANALYSIS)
                if composite.rio.crs is None:
                    composite.attrs["crs"] = CRS_ANALYSIS
            except Exception:
                pass

            # Write COG
            write_cog(composite, cog_path)

            # Write sidecar
            write_sidecar(
                cog_path,
                index_name=idx,
                period=period,
                items=items,
                valid_pixel_fraction=valid_fraction,
                cloud_threshold_pct=max_cloud,
                resolution_m=resolution_m,
                bbox_4326=bbox_4326,
                composite_method=composite_method,
                endpoint=endpoint,
                collection=collection,
            )

            outputs[idx] = cog_path

        except Exception as exc:
            logger.error("%s %s: processing failed — %s", period, idx, exc, exc_info=True)

    return outputs


# ── Optional GEE backend ──────────────────────────────────────────────────────


def _process_month_gee(
    period: str,
    indices: list[str],
    config: dict[str, Any],
) -> dict[str, Path]:
    """
    Google Earth Engine backend for process_month.

    Called automatically when sources.use_gee: true in config.yaml.
    Requires the [gee] optional dependency:
        pip install 'observatorio-palmeral[gee]'

    This implementation downloads composite images via the GEE Thumbnail API,
    which is suitable for small AOIs (< ~50 km²).  For larger areas, GEE
    Export tasks should be used instead — see the GEE documentation.

    Limitations (prototype)
    -----------------------
    * Thumbnail API has a size limit (~8 MP per tile).  The Palmeral AOI
      at 10 m would be ~140 × 60 px = ~8 400 pixels — well within limits.
    * The exported image is a GeoTIFF (not a COG); it is post-processed by
      write_cog to produce a COG-compliant output.
    * EE authentication must be initialised before this function is called.
      Run ``earthengine authenticate`` in the terminal once.
    * The GEE SCL-equivalent mask uses the QA60 band (coarser than SCL).
    """
    try:
        import ee
        import requests
    except ImportError as exc:
        raise ImportError(
            "earthengine-api and requests are required for the GEE backend. "
            "Install with: pip install 'observatorio-palmeral[gee]' requests"
        ) from exc

    gee_cfg = config.get("sources", {}).get("gee", {})
    project = gee_cfg.get("project") or os.environ.get("GEE_PROJECT")
    s2_collection = gee_cfg.get("collections", {}).get("sentinel2", "COPERNICUS/S2_SR_HARMONIZED")

    if not project:
        raise ValueError(
            "GEE project is not set. "
            "Set sources.gee.project in config.yaml or export GEE_PROJECT=<project-id>."
        )

    logger.info("Initialising Google Earth Engine (project: %s) …", project)
    ee.Initialize(project=project)

    start_date, end_date = _period_daterange(period)
    bbox_4326 = _aoi_bbox_4326(config)
    lon_min, lat_min, lon_max, lat_max = bbox_4326
    aoi = ee.Geometry.BBox(lon_min, lat_min, lon_max, lat_max)

    # ── Sentinel-2 SCL-based cloud mask (GEE) ─────────────────────────────
    def _gee_mask_clouds(image: Any) -> Any:
        """Mask clouds using the SCL band (same logic as the STAC pipeline)."""
        scl = image.select("SCL")
        # Clear: vegetation=4, non-veg=5, water=6
        clear = scl.eq(4).Or(scl.eq(5)).Or(scl.eq(6))
        return image.updateMask(clear).divide(S2_SCALE)

    collection = (
        ee.ImageCollection(s2_collection)
        .filterBounds(aoi)
        .filterDate(start_date, end_date)
        .filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", 70))
        .map(_gee_mask_clouds)
    )

    n_images = collection.size().getInfo()
    logger.info("GEE: %d images found for %s.", n_images, period)
    if n_images == 0:
        logger.warning("%s: no GEE images found.", period)
        return {}

    composite = collection.median()

    outputs: dict[str, Path] = {}
    composite_method = config.get("compositing", {}).get("method", "median")

    for idx in indices:
        out_dir = PROCESSED_DIR / idx
        out_dir.mkdir(parents=True, exist_ok=True)
        stem = _output_stem(idx, period)
        cog_path = out_dir / f"{stem}.tif"

        if cog_path.exists():
            logger.info("%s already exists — skipping.", cog_path.name)
            outputs[idx] = cog_path
            continue

        # Map index to GEE band expression
        _GEE_EXPRESSIONS: dict[str, Any] = {
            "ndvi": composite.normalizedDifference(["B8", "B4"]).rename("ndvi"),
            "evi": composite.expression(
                "2.5 * (NIR - RED) / (NIR + 6 * RED - 7.5 * BLUE + 1)",
                {"NIR": composite.select("B8"), "RED": composite.select("B4"),
                 "BLUE": composite.select("B2")},
            ).rename("evi"),
            "ndmi": composite.normalizedDifference(["B8", "B11"]).rename("ndmi"),
            "ndre": composite.normalizedDifference(["B8", "B5"]).rename("ndre"),
        }

        if idx not in _GEE_EXPRESSIONS:
            logger.error("GEE backend does not support index '%s'.", idx)
            continue

        index_image = _GEE_EXPRESSIONS[idx]

        logger.info("Downloading GEE composite for %s %s …", idx, period)
        try:
            url = index_image.getDownloadURL(
                {
                    "scale": 10,
                    "crs": CRS_ANALYSIS,
                    "region": aoi,
                    "format": "GEO_TIFF",
                    "filePerBand": False,
                }
            )
            response = requests.get(url, timeout=300)
            response.raise_for_status()

            # Save raw GeoTIFF to temp file, then convert to COG
            with tempfile.NamedTemporaryFile(suffix=".tif", delete=False) as raw_tmp:
                raw_tmp.write(response.content)
                raw_tmp_path = Path(raw_tmp.name)

            try:
                import rioxarray
                import xarray as xr

                da = rioxarray.open_rasterio(raw_tmp_path).squeeze("band", drop=True)
                da = da.rio.set_crs(CRS_ANALYSIS)
                write_cog(da, cog_path)
            finally:
                raw_tmp_path.unlink(missing_ok=True)

            # Write a minimal sidecar (GEE does not return scene IDs easily)
            sidecar = {
                "product_id": stem,
                "index": idx,
                "period": period,
                "source": "gee-export",
                "gee_collection": s2_collection,
                "n_scenes": n_images,
                "composite_method": composite_method,
                "crs": CRS_ANALYSIS,
                "aoi_bbox_4326": list(bbox_4326),
                "nodata_value": _COG_NODATA,
                "output_path": str(cog_path.relative_to(_ROOT)),
                "computed_at": datetime.now(timezone.utc).isoformat(),
                "pipeline_version": "0.1.0-prototype",
            }
            with cog_path.with_suffix(".json").open("w") as fh:
                json.dump(sidecar, fh, indent=2)

            outputs[idx] = cog_path

        except Exception as exc:
            logger.error("GEE %s %s failed: %s", idx, period, exc, exc_info=True)

    return outputs


# ── Month iteration ───────────────────────────────────────────────────────────


def _iter_months(start: str, end: str) -> list[str]:
    """
    Return a list of YYYY-MM strings from start to end (inclusive).

    Parameters
    ----------
    start, end : str
        Month strings in YYYY-MM format.
    """
    sy, sm = int(start[:4]), int(start[5:7])
    ey, em = int(end[:4]), int(end[5:7])

    months = []
    y, m = sy, sm
    while (y, m) <= (ey, em):
        months.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            m = 1
            y += 1
    return months


def run(
    start: str,
    end: str,
    indices: list[str],
    config: dict[str, Any],
) -> dict[str, dict[str, Path]]:
    """
    Process a range of months for all requested indices.

    Parameters
    ----------
    start, end : str
        YYYY-MM start and end months (inclusive).
    indices : list[str]
        Indices to compute per month.
    config : dict
        Loaded config.yaml content.

    Returns
    -------
    Nested dict: {period → {index → cog_path}}
    """
    use_gee = config.get("sources", {}).get("use_gee", False)
    processor = _process_month_gee if use_gee else process_month

    months = _iter_months(start, end)
    logger.info(
        "Processing %d month(s) [%s → %s] | indices: %s | backend: %s",
        len(months), start, end, indices, "GEE" if use_gee else "STAC",
    )

    results: dict[str, dict[str, Path]] = {}
    for period in months:
        logger.info("====== %s ======", period)
        results[period] = processor(period, indices, config)

    # Summary
    n_ok = sum(len(v) for v in results.values())
    n_expected = len(months) * len(indices)
    logger.info(
        "Done. %d/%d index-months produced successfully.",
        n_ok, n_expected,
    )
    return results


# ── CLI ───────────────────────────────────────────────────────────────────────


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m palmeral.ingest.sentinel2",
        description="Fetch Sentinel-2 L2A and compute monthly composites for the Palmeral AOI.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
examples:
  # All indices, single month
  python -m palmeral.ingest.sentinel2 --start 2024-06 --end 2024-06

  # Only NDVI and NDRE, full year
  python -m palmeral.ingest.sentinel2 --start 2024-01 --end 2024-12 --index ndvi ndre

  # Use GEE backend
  python -m palmeral.ingest.sentinel2 --start 2024-06 --gee

outputs:
  data/processed/{index}/{index}_s2_monthly_{YYYY-MM}_composite.tif  (COG, EPSG:25830)
  data/processed/{index}/{index}_s2_monthly_{YYYY-MM}_composite.json (metadata sidecar)
""",
    )
    today = date.today()
    default_period = f"{today.year}-{today.month - 1:02d}" if today.month > 1 else f"{today.year - 1}-12"

    parser.add_argument(
        "--start",
        required=True,
        metavar="YYYY-MM",
        help="First month to process (inclusive).",
    )
    parser.add_argument(
        "--end",
        default=None,
        metavar="YYYY-MM",
        help="Last month to process (inclusive). Defaults to --start.",
    )
    parser.add_argument(
        "--index",
        nargs="+",
        choices=ALL_INDICES + ["all"],
        default=["all"],
        metavar="INDEX",
        help=f"Index/indices to compute. Use 'all' for all ({', '.join(ALL_INDICES)}). Default: all.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        metavar="PATH",
        help="Path to config YAML (default: config/config.yaml).",
    )
    parser.add_argument(
        "--gee",
        action="store_true",
        help="Use the Google Earth Engine backend (overrides sources.use_gee in config).",
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Enable DEBUG-level logging.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    """CLI entry point: python -m palmeral.ingest.sentinel2 [options]."""
    args = _parse_args(argv)

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    config = _load_config(args.config)

    # CLI --gee flag overrides config
    if args.gee:
        config.setdefault("sources", {})["use_gee"] = True

    indices = ALL_INDICES if "all" in args.index else args.index
    end = args.end or args.start

    run(start=args.start, end=end, indices=indices, config=config)


if __name__ == "__main__":
    main()
