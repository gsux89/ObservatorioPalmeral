"""
palmeral.ingest.climate
=======================
Monthly climate context layers for the Observatorio del Palmeral de Elche:

  1. PRECIPITATION — monthly total (mm) and anomaly vs. a climatological
     baseline (default 1991–2020), derived from ERA5-Land, CHIRPS v2.0, or an
     AEMET station/grid adapter (placeholder).

  2. SOIL MOISTURE — monthly mean volumetric soil water content (m³/m³, 0–7 cm
     depth) and anomaly, derived from ERA5-Land swvl1, NASA SMAP (placeholder),
     or ESA SMOS (placeholder).  A Sentinel-1 SAR-backscatter proxy is noted as
     a deferred option.

Spatial resolution note — these are context layers, not per-huerto truth
------------------------------------------------------------------------
At the spatial resolutions of available climate datasets the entire 5×3 km
Palmeral AOI is covered by only 1–4 pixels:

  ERA5-Land   ~9 km (0.1°)   → ≈ 1 pixel over the AOI
  CHIRPS v2.0 ~5 km (0.05°)  → ≈ 1–4 pixels over the AOI
  ERA5 std    ~31 km          → << 1 pixel (used in catalogue for context only)
  SMAP        36 km standard, 9 km enhanced → coarser than ERA5-Land
  SMOS        ~25–50 km       → very coarse; regional signal only

These products provide the regional meteorological context used in the monthly
bulletin and the IEP (precipitation stress) indicator.  They are not a
substitute for in-situ rain-gauge data or high-resolution SAR soil moisture.

Outputs are reprojected to EPSG:25830 to match the pipeline's analysis CRS,
but a 9 km grid cell rendered at 5 m/pixel conveys no additional spatial
information.  Inspect n_valid_pixels in the sidecar; values of 1–4 are normal.

Climatological baseline
-----------------------
Anomaly = value(Y, M) − baseline_mean(M)

where baseline_mean(M) is the mean of all available values for the same
calendar month within [baseline_start, baseline_end] (default 1991–2020) in
the accumulated Parquet time-series.  Baseline is not available until at least
min_baseline_years (default 5) of historical data have been processed.

To build a baseline from scratch (ERA5-Land historical backfill):
  python -m palmeral.ingest.climate --product precip --start 1991-01 --end 2020-12

Supported sources
-----------------
Precipitation:
  era5land  ERA5-Land monthly reanalysis (~9 km, Copernicus CDS).  Requires
            cdsapi and a ~/.cdsapirc file.  Install: pip install cdsapi.
  chirps    CHIRPS v2.0 global monthly (~5 km, UCSB/CHG).  Public, no auth
            required.  Data are read as COG via HTTP range requests.
  aemet     AEMET OpenData API (placeholder).  Requires AEMET_API_KEY env var
            and a station-to-grid interpolation step not yet implemented.

Soil moisture:
  era5land  ERA5-Land volumetric soil water layer 1 (0-7 cm, ~9 km, CDS).
  smap      NASA SMAP L3 (placeholder).  Requires Earthdata authentication
            (EARTHDATA_USER / EARTHDATA_PASS env vars).
  smos      ESA SMOS L3 (placeholder).  Requires CATDS or ISDC account.
  sentinel1 Sentinel-1 backscatter proxy — deferred to a later phase; not
            implemented here.  See docs/product/modules.md.

ERA5-Land precipitation units note
-----------------------------------
With product_type='monthly_averaged_reanalysis', the CDS API returns
total_precipitation (tp) as the mean *daily* rate in m/day.  The module
converts to a monthly total:
  mm_per_month = tp [m/day] × days_in_month × 1000
If a future API version returns a monthly cumulative (m/month), set
  climate.era5land.precip_is_daily_rate: false  in config.yaml
and the module will skip the days_in_month factor.

CDS API setup (ERA5-Land)
--------------------------
  pip install 'observatorio-palmeral[era5]'
  # Create ~/.cdsapirc with content:
  #   url: https://cds.climate.copernicus.eu/api/v2
  #   key: <UID>:<API-KEY>
  # Register at: https://cds.climate.copernicus.eu/api-how-to

Output files (per product, per source, per month)
-------------------------------------------------
  data/processed/precip/precip_era5land_monthly_2024-06_composite.tif    ← COG mm
  data/processed/precip/precip_anom_era5land_monthly_2024-06_composite.tif ← anom mm
  data/processed/precip/precip_era5land_monthly_2024-06_composite.json   ← sidecar
  data/processed/sm/sm_era5land_monthly_2024-06_composite.tif            ← COG m³/m³
  data/processed/sm/sm_anom_era5land_monthly_2024-06_composite.tif       ← anom
  data/processed/sm/sm_era5land_monthly_2024-06_composite.json
  data/processed/timeseries/timeseries_precip_era5land_monthly_aoi.parquet
  data/processed/timeseries/timeseries_sm_era5land_monthly_aoi.parquet
  data/raw/era5land/precip_2024-06.nc                                     ← cached raw

CLI
---
  # ERA5-Land precipitation, single month
  python -m palmeral.ingest.climate --product precip --start 2024-06 --precip-source era5land

  # CHIRPS precipitation, date range
  python -m palmeral.ingest.climate --product precip --start 2024-01 --end 2024-12 \\
      --precip-source chirps

  # ERA5-Land soil moisture
  python -m palmeral.ingest.climate --product sm --start 2024-06 --sm-source era5land

  # Both products, ERA5-Land for both
  python -m palmeral.ingest.climate --product all --start 2024-01 --end 2024-12

  # Historical baseline backfill (precipitation)
  python -m palmeral.ingest.climate --product precip --start 1991-01 --end 2020-12
"""

from __future__ import annotations

import abc
import argparse
import json
import logging
import os
import sys
import tempfile
from calendar import monthrange
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np
import pandas as pd
import rasterio
import rasterio.shutil as rio_shutil
import rasterio.transform as rasterio_transform
import yaml
from rasterio.crs import CRS
from rasterio.enums import Resampling
from rasterio.warp import calculate_default_transform, reproject as rio_reproject

logger = logging.getLogger(__name__)

# ── Constants ─────────────────────────────────────────────────────────────────

_ROOT = Path(__file__).resolve().parents[2]
_CRS_ANALYSIS = "EPSG:25830"
_CRS_SOURCE = "EPSG:4326"
_COG_NODATA = -9_999.0

_COG_PROFILE: dict[str, Any] = {
    "driver": "GTiff",
    "dtype": "float32",
    "compress": "deflate",
    "predictor": 3,
    "tiled": True,
    "blockxsize": 256,
    "blockysize": 256,
    "interleave": "band",
}

_PROCESSED_PRECIP = _ROOT / "data" / "processed" / "precip"
_PROCESSED_SM = _ROOT / "data" / "processed" / "sm"
_TIMESERIES_DIR = _ROOT / "data" / "processed" / "timeseries"
_RAW_ERA5LAND = _ROOT / "data" / "raw" / "era5land"
_RAW_CHIRPS = _ROOT / "data" / "raw" / "chirps"

# ── Fetch result type ─────────────────────────────────────────────────────────


class _FetchResult(NamedTuple):
    data: np.ndarray       # 2-D float32, native CRS/units
    transform: Any         # rasterio Affine (pixel → CRS coordinates)
    crs: str               # source CRS, e.g. "EPSG:4326"
    nodata: float          # nodata sentinel in *data*
    n_valid_pixels: int    # count of non-nodata pixels


# ── Abstract adapter ──────────────────────────────────────────────────────────


class ClimateAdapter(abc.ABC):
    """Base class for all climate data adapters."""

    VARIABLE: str          # 'precip' or 'sm'
    SOURCE_ABBR: str       # used in filenames: 'era5land', 'chirps', etc.
    UNITS: str             # natural units of the fetched data: 'mm' or 'm3_per_m3'
    RESOLUTION_KM: float   # approximate pixel size for documentation
    DESCRIPTION: str

    @abc.abstractmethod
    def fetch(
        self,
        year: int,
        month: int,
        bbox_4326: tuple[float, float, float, float],
        cache_dir: Path,
        *,
        config: dict[str, Any],
    ) -> _FetchResult:
        """
        Retrieve the monthly climate layer for the AOI.

        Parameters
        ----------
        year, month : int
        bbox_4326 : tuple[float, float, float, float]
            (west, south, east, north) in WGS 84.
        cache_dir : Path
            Directory for raw downloaded files.
        config : dict
            Full pipeline config (climate sub-dict accessible via
            config.get('climate', {})).

        Returns
        -------
        _FetchResult
            Data array in natural units, rasterio Affine transform, source CRS,
            nodata value, and valid pixel count.
        """


# ── ERA5-Land precipitation adapter ──────────────────────────────────────────


class ERA5LandPrecipAdapter(ClimateAdapter):
    """
    ERA5-Land monthly total precipitation via the Copernicus CDS API.

    Variable : total_precipitation (tp), returned as m/day (mean daily rate).
    Monthly total (mm) = tp × days_in_month × 1000.
    Resolution : ~9 km (0.1°).
    Auth : ~/.cdsapirc  (see module docstring for setup).
    """

    VARIABLE = "precip"
    SOURCE_ABBR = "era5land"
    UNITS = "mm"
    RESOLUTION_KM = 9.0
    DESCRIPTION = "ERA5-Land monthly total precipitation (Copernicus CDS, ~9 km)"

    def fetch(self, year, month, bbox_4326, cache_dir, *, config):
        try:
            import cdsapi
        except ImportError as exc:
            raise ImportError(
                "cdsapi is required for ERA5-Land access. "
                "Install with: pip install 'observatorio-palmeral[era5]'"
            ) from exc

        import xarray as xr

        cache_dir.mkdir(parents=True, exist_ok=True)
        nc_path = cache_dir / f"precip_{year}-{month:02d}.nc"

        west, south, east, north = bbox_4326
        buf = config.get("climate", {}).get("era5land", {}).get("aoi_buffer_deg", 0.2)
        area = [north + buf, west - buf, south - buf, east + buf]  # [N, W, S, E]

        if not nc_path.exists():
            logger.info("Downloading ERA5-Land precipitation %d-%02d via CDS API…", year, month)
            client = cdsapi.Client(quiet=True)
            client.retrieve(
                "reanalysis-era5-land-monthly-means",
                {
                    "product_type": "monthly_averaged_reanalysis",
                    "variable": ["total_precipitation"],
                    "year": str(year),
                    "month": f"{month:02d}",
                    "time": "00:00",
                    "area": area,
                    "format": "netcdf",
                },
                str(nc_path),
            )
        else:
            logger.debug("Using cached ERA5-Land precipitation: %s", nc_path.name)

        ds = xr.open_dataset(nc_path)
        da = ds["tp"].isel(time=0)

        is_daily_rate = config.get("climate", {}).get("era5land", {}).get(
            "precip_is_daily_rate", True
        )
        days = monthrange(year, month)[1]
        factor = 1000.0 * (days if is_daily_rate else 1)

        data = (da.values.astype(np.float32) * factor)
        data = np.where(data < 0, 0.0, data)  # precipitation cannot be negative

        lats = da.latitude.values  # descending
        lons = da.longitude.values  # ascending
        res_y = abs(float(lats[0] - lats[1])) if len(lats) > 1 else 0.1
        res_x = abs(float(lons[1] - lons[0])) if len(lons) > 1 else 0.1
        transform = rasterio_transform.from_origin(
            west=float(lons[0]) - res_x / 2,
            north=float(lats[0]) + res_y / 2,
            xsize=res_x,
            ysize=res_y,
        )
        n_valid = int(np.isfinite(data).sum())
        return _FetchResult(data, transform, _CRS_SOURCE, _COG_NODATA, n_valid)


# ── CHIRPS adapter ────────────────────────────────────────────────────────────


class CHIRPSAdapter(ClimateAdapter):
    """
    CHIRPS v2.0 monthly precipitation via HTTP COG range-request.

    Resolution : ~5 km (0.05°).  No authentication required.
    URL template : configurable via climate.chirps.url_template in config.yaml.
    Default       : https://data.chc.ucsb.edu/products/CHIRPS-2.0/global_monthly/
                    cogs/chirps-v2.0.{year}.{month:02d}.cog.tif
    """

    VARIABLE = "precip"
    SOURCE_ABBR = "chirps"
    UNITS = "mm"
    RESOLUTION_KM = 5.0
    DESCRIPTION = "CHIRPS v2.0 monthly precipitation (UCSB/CHG, ~5 km, no auth)"

    _DEFAULT_URL = (
        "https://data.chc.ucsb.edu/products/CHIRPS-2.0/"
        "global_monthly/cogs/chirps-v2.0.{year}.{month:02d}.cog.tif"
    )
    _CHIRPS_NODATA = -9999.0

    def fetch(self, year, month, bbox_4326, cache_dir, *, config):
        from rasterio.windows import from_bounds

        url_tpl = config.get("climate", {}).get("chirps", {}).get(
            "url_template", self._DEFAULT_URL
        )
        url = url_tpl.format(year=year, month=month)

        cache_dir.mkdir(parents=True, exist_ok=True)
        cache_path = cache_dir / f"chirps-v2.0.{year}.{month:02d}.cog.tif"

        west, south, east, north = bbox_4326

        if cache_path.exists():
            logger.debug("Using cached CHIRPS: %s", cache_path.name)
            src_path: str | Path = cache_path
        else:
            logger.info("Reading CHIRPS %d-%02d from %s (windowed)", year, month, url)
            src_path = url

        try:
            with rasterio.open(src_path) as src:
                window = from_bounds(west, south, east, north, src.transform)
                # Expand by 1 pixel on each side to avoid edge gaps
                window = window.expand(1)
                data = src.read(1, window=window, out_dtype="float32")
                transform = src.window_transform(window)
                crs = src.crs.to_string()
                file_nodata = src.nodata if src.nodata is not None else self._CHIRPS_NODATA
        except Exception as exc:
            raise RuntimeError(
                f"Failed to read CHIRPS data for {year}-{month:02d} from {src_path}: {exc}"
            ) from exc

        data = np.where(data == file_nodata, _COG_NODATA, data)
        data = np.where(data < 0, _COG_NODATA, data)  # CHIRPS uses -9999 for nodata
        n_valid = int((data != _COG_NODATA).sum())
        return _FetchResult(data, transform, crs, _COG_NODATA, n_valid)


# ── AEMET adapter (placeholder) ───────────────────────────────────────────────


class AEMETAdapter(ClimateAdapter):
    """
    AEMET OpenData API precipitation adapter — placeholder, not yet implemented.

    To implement: request a free API key at https://opendata.aemet.es/,
    set AEMET_API_KEY in the environment, query the monthly climatology
    endpoint, and interpolate station values to a regular grid over the AOI.
    """

    VARIABLE = "precip"
    SOURCE_ABBR = "aemet"
    UNITS = "mm"
    RESOLUTION_KM = float("nan")
    DESCRIPTION = "AEMET OpenData station/grid precipitation (placeholder)"

    def fetch(self, year, month, bbox_4326, cache_dir, *, config):
        raise NotImplementedError(
            "AEMET adapter is a placeholder. "
            "Set AEMET_API_KEY and implement station interpolation in "
            "palmeral/ingest/climate.py::AEMETAdapter.fetch()."
        )


# ── ERA5-Land soil moisture adapter ──────────────────────────────────────────


class ERA5LandSMAdapter(ClimateAdapter):
    """
    ERA5-Land monthly volumetric soil water content (layer 1, 0–7 cm) via CDS.

    Variable     : volumetric_soil_water_layer_1 (swvl1), m³/m³.
    Typical range: 0.02 (very dry) – 0.45 (field capacity for clay loam).
    Resolution   : ~9 km (0.1°).
    Auth         : ~/.cdsapirc.
    """

    VARIABLE = "sm"
    SOURCE_ABBR = "era5land"
    UNITS = "m3_per_m3"
    RESOLUTION_KM = 9.0
    DESCRIPTION = "ERA5-Land volumetric soil water content 0–7 cm (CDS, ~9 km)"

    def fetch(self, year, month, bbox_4326, cache_dir, *, config):
        try:
            import cdsapi
        except ImportError as exc:
            raise ImportError(
                "cdsapi is required for ERA5-Land access. "
                "Install with: pip install 'observatorio-palmeral[era5]'"
            ) from exc

        import xarray as xr

        cache_dir.mkdir(parents=True, exist_ok=True)
        nc_path = cache_dir / f"sm_{year}-{month:02d}.nc"

        west, south, east, north = bbox_4326
        buf = config.get("climate", {}).get("era5land", {}).get("aoi_buffer_deg", 0.2)
        area = [north + buf, west - buf, south - buf, east + buf]

        if not nc_path.exists():
            logger.info("Downloading ERA5-Land soil moisture %d-%02d via CDS API…", year, month)
            client = cdsapi.Client(quiet=True)
            client.retrieve(
                "reanalysis-era5-land-monthly-means",
                {
                    "product_type": "monthly_averaged_reanalysis",
                    "variable": ["volumetric_soil_water_layer_1"],
                    "year": str(year),
                    "month": f"{month:02d}",
                    "time": "00:00",
                    "area": area,
                    "format": "netcdf",
                },
                str(nc_path),
            )
        else:
            logger.debug("Using cached ERA5-Land soil moisture: %s", nc_path.name)

        ds = xr.open_dataset(nc_path)
        da = ds["swvl1"].isel(time=0)

        data = da.values.astype(np.float32)
        data = np.where((data < 0) | (data > 1), _COG_NODATA, data)

        lats = da.latitude.values
        lons = da.longitude.values
        res_y = abs(float(lats[0] - lats[1])) if len(lats) > 1 else 0.1
        res_x = abs(float(lons[1] - lons[0])) if len(lons) > 1 else 0.1
        transform = rasterio_transform.from_origin(
            west=float(lons[0]) - res_x / 2,
            north=float(lats[0]) + res_y / 2,
            xsize=res_x,
            ysize=res_y,
        )
        n_valid = int(np.isfinite(data).sum() - (data == _COG_NODATA).sum())
        return _FetchResult(data, transform, _CRS_SOURCE, _COG_NODATA, n_valid)


# ── SMAP adapter (placeholder) ────────────────────────────────────────────────


class SMAPAdapter(ClimateAdapter):
    """
    NASA SMAP L3 soil moisture adapter — placeholder, not yet implemented.

    Access via NASA Earthdata (EARTHDATA_USER / EARTHDATA_PASS env vars).
    Standard product: SPL3SMP (36 km) or SPL3SMP_E (9 km Enhanced).
    Available from April 2015.
    """

    VARIABLE = "sm"
    SOURCE_ABBR = "smap"
    UNITS = "m3_per_m3"
    RESOLUTION_KM = 9.0
    DESCRIPTION = "NASA SMAP L3 soil moisture (placeholder, ~9–36 km)"

    def fetch(self, year, month, bbox_4326, cache_dir, *, config):
        raise NotImplementedError(
            "SMAP adapter is a placeholder. "
            "Set EARTHDATA_USER and EARTHDATA_PASS and implement "
            "the SPL3SMP_E download in palmeral/ingest/climate.py::SMAPAdapter.fetch()."
        )


# ── SMOS adapter (placeholder) ────────────────────────────────────────────────


class SMOSAdapter(ClimateAdapter):
    """
    ESA SMOS L3 soil moisture adapter — placeholder, not yet implemented.

    Access via CATDS (catds.fr) or ISDC.  Resolution ~25–50 km.
    Available from November 2009.
    """

    VARIABLE = "sm"
    SOURCE_ABBR = "smos"
    UNITS = "m3_per_m3"
    RESOLUTION_KM = 35.0
    DESCRIPTION = "ESA SMOS L3 soil moisture (placeholder, ~25–50 km)"

    def fetch(self, year, month, bbox_4326, cache_dir, *, config):
        raise NotImplementedError(
            "SMOS adapter is a placeholder. "
            "Implement CATDS/ISDC data access in palmeral/ingest/climate.py::SMOSAdapter.fetch()."
        )


# ── Source registries ─────────────────────────────────────────────────────────

PRECIP_SOURCES: dict[str, type[ClimateAdapter]] = {
    "era5land": ERA5LandPrecipAdapter,
    "chirps": CHIRPSAdapter,
    "aemet": AEMETAdapter,
}

SM_SOURCES: dict[str, type[ClimateAdapter]] = {
    "era5land": ERA5LandSMAdapter,
    "smap": SMAPAdapter,
    "smos": SMOSAdapter,
    # sentinel1: deferred to a later phase (see docs/product/modules.md)
}


def _get_adapter(variable: str, source_name: str) -> ClimateAdapter:
    registry = PRECIP_SOURCES if variable == "precip" else SM_SOURCES
    if source_name not in registry:
        valid = list(registry)
        raise ValueError(
            f"Unknown {variable} source '{source_name}'. Valid: {valid}"
        )
    return registry[source_name]()


# ── Raster helpers ────────────────────────────────────────────────────────────


def _reproject_to_analysis_crs(
    data: np.ndarray,
    src_transform: Any,
    src_crs: str,
    dst_crs: str = _CRS_ANALYSIS,
    nodata: float = _COG_NODATA,
) -> tuple[np.ndarray, Any]:
    """Reproject *data* from *src_crs* to *dst_crs*, returning (array, transform)."""
    if src_crs == dst_crs:
        return data, src_transform

    height, width = data.shape
    bounds = rasterio_transform.array_bounds(height, width, src_transform)
    dst_transform, dst_w, dst_h = calculate_default_transform(
        CRS.from_string(src_crs),
        CRS.from_string(dst_crs),
        width,
        height,
        *bounds,
    )
    dst = np.full((dst_h, dst_w), fill_value=nodata, dtype=np.float32)
    rio_reproject(
        source=data,
        destination=dst,
        src_transform=src_transform,
        src_crs=CRS.from_string(src_crs),
        dst_transform=dst_transform,
        dst_crs=CRS.from_string(dst_crs),
        resampling=Resampling.bilinear,
        src_nodata=nodata,
        dst_nodata=nodata,
    )
    return dst, dst_transform


def _write_cog(
    data: np.ndarray,
    transform: Any,
    crs: str,
    nodata: float,
    output_path: Path,
) -> None:
    """Write *data* as a Cloud-Optimised GeoTIFF to *output_path*."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    height, width = data.shape
    profile = {
        **_COG_PROFILE,
        "count": 1,
        "height": height,
        "width": width,
        "crs": CRS.from_string(crs),
        "transform": transform,
        "nodata": nodata,
    }
    with tempfile.NamedTemporaryFile(suffix=".tif", delete=False) as tmp:
        tmp_path = Path(tmp.name)

    try:
        with rasterio.open(tmp_path, "w", **profile) as dst:
            dst.write(data[np.newaxis, :, :])
        with rasterio.open(tmp_path, "r+") as dst:
            dst.build_overviews([2, 4], Resampling.average)
            dst.update_tags(ns="rio_overview", resampling="average")
        with rasterio.open(tmp_path) as src:
            rio_shutil.copy(src, output_path, copy_src_overviews=True, **_COG_PROFILE)
    finally:
        tmp_path.unlink(missing_ok=True)


def _write_sidecar(
    output_path: Path,
    *,
    variable: str,
    source_name: str,
    period: str,
    units: str,
    resolution_km: float,
    aoi_mean: float | None,
    aoi_std: float | None,
    aoi_anomaly: float | None,
    baseline_period: str | None,
    baseline_mean: float | None,
    baseline_available: bool,
    n_valid_pixels: int,
    n_aoi_pixels: int,
    adapter_description: str,
) -> None:
    sidecar_path = output_path.with_suffix(".json")
    payload = {
        "variable": variable,
        "source": source_name,
        "period": period,
        "units": units,
        "resolution_km_approx": resolution_km,
        "spatial_coverage_note": (
            f"Context layer — entire Palmeral AOI covered by ~{n_aoi_pixels} pixel(s) "
            f"at {resolution_km:.0f} km resolution. Not per-huerto truth."
        ),
        "aoi_mean": aoi_mean,
        "aoi_std": aoi_std,
        "aoi_anomaly": aoi_anomaly,
        "baseline_period": baseline_period,
        "baseline_mean": baseline_mean,
        "baseline_available": baseline_available,
        "n_valid_pixels": n_valid_pixels,
        "n_aoi_pixels": n_aoi_pixels,
        "adapter": adapter_description,
        "crs": _CRS_ANALYSIS,
        "computed_at": datetime.now(timezone.utc).isoformat(),
    }
    with sidecar_path.open("w") as fh:
        json.dump(payload, fh, indent=2, default=str)


# ── Baseline and time-series helpers ──────────────────────────────────────────


def _ts_path(variable: str, source_abbr: str) -> Path:
    return _TIMESERIES_DIR / f"timeseries_{variable}_{source_abbr}_monthly_aoi.parquet"


def _load_ts(ts_path: Path) -> pd.DataFrame:
    return pd.read_parquet(ts_path) if ts_path.exists() else pd.DataFrame()


def _append_to_ts(new_row: dict[str, Any], ts_path: Path) -> None:
    ts_path.parent.mkdir(parents=True, exist_ok=True)
    new_df = pd.DataFrame([new_row])
    key_cols = ["period", "variable", "source"]

    if ts_path.exists():
        existing = pd.read_parquet(ts_path)
        incoming_keys = set(new_df[key_cols].itertuples(index=False, name=None))
        mask = existing[key_cols].apply(lambda r: tuple(r) in incoming_keys, axis=1)
        existing = existing[~mask]
        combined = pd.concat([existing, new_df], ignore_index=True)
    else:
        combined = new_df

    combined = combined.sort_values(["period", "variable", "source"]).reset_index(drop=True)
    combined.to_parquet(ts_path, index=False, engine="pyarrow", compression="snappy")
    logger.debug("Timeseries updated: %s (%d rows)", ts_path.name, len(combined))


def _compute_baseline(
    ts: pd.DataFrame,
    period: str,
    variable: str,
    source_abbr: str,
    baseline_start: int = 1991,
    baseline_end: int = 2020,
    min_years: int = 5,
) -> tuple[float | None, bool]:
    """
    Compute the climatological mean for the same calendar month from the Parquet
    time-series, restricted to [baseline_start, baseline_end].

    Returns (baseline_mean, baseline_available).
    """
    if ts.empty:
        return None, False

    cal_month = int(period[5:7])

    rows = ts[
        (ts["variable"] == variable)
        & (ts["source"] == source_abbr)
        & (ts["period"].str[5:7].astype(int) == cal_month)
        & (ts["period"].str[:4].astype(int) >= baseline_start)
        & (ts["period"].str[:4].astype(int) <= baseline_end)
        # Exclude the period being computed to avoid data leakage
        & (ts["period"] < period)
    ]

    valid = rows["aoi_mean"].dropna()
    if len(valid) < min_years:
        return None, False

    return float(valid.mean()), True


# ── Core month processor ──────────────────────────────────────────────────────


def _process_month(
    period: str,
    adapter: ClimateAdapter,
    output_dir: Path,
    ts_path: Path,
    config: dict[str, Any],
) -> dict[str, Path]:
    """
    Fetch, reproject, compute anomaly, and write outputs for one month.

    Returns
    -------
    dict[str, Path]
        Keys: 'cog', 'cog_anom', 'parquet'.  Empty dict on failure.
    """
    year, month = int(period[:4]), int(period[5:7])
    variable = adapter.VARIABLE
    source_abbr = adapter.SOURCE_ABBR

    cache_dir = _RAW_ERA5LAND if source_abbr == "era5land" else _RAW_CHIRPS

    bbox_4326: tuple[float, float, float, float] = tuple(
        config.get("aoi", {}).get("bbox", [-0.720, 38.255, -0.670, 38.280])
    )  # type: ignore[assignment]

    # ── Fetch ──────────────────────────────────────────────────────────────────
    logger.info("[%s] Fetching %s/%s…", period, variable, source_abbr)
    try:
        result = adapter.fetch(year, month, bbox_4326, cache_dir, config=config)
    except Exception:
        logger.exception("[%s] Fetch failed for %s/%s", period, variable, source_abbr)
        return {}

    # ── Reproject to analysis CRS ──────────────────────────────────────────────
    data_25830, transform_25830 = _reproject_to_analysis_crs(
        result.data, result.transform, result.crs
    )

    # ── AOI statistics ─────────────────────────────────────────────────────────
    valid_mask = (data_25830 != _COG_NODATA) & np.isfinite(data_25830)
    valid_vals = data_25830[valid_mask]
    n_aoi_pixels = int(data_25830.size)
    aoi_mean = float(valid_vals.mean()) if valid_vals.size > 0 else None
    aoi_std = float(valid_vals.std()) if valid_vals.size > 1 else None

    if aoi_mean is None:
        logger.warning("[%s] No valid pixels found for %s/%s", period, variable, source_abbr)

    # ── Baseline and anomaly ───────────────────────────────────────────────────
    clim_cfg = config.get("climate", {})
    existing_ts = _load_ts(ts_path)
    baseline_start = int(clim_cfg.get("baseline_start", 1991))
    baseline_end = int(clim_cfg.get("baseline_end", 2020))
    min_years = int(clim_cfg.get("min_baseline_years", 5))

    baseline_mean, baseline_available = _compute_baseline(
        existing_ts, period, variable, source_abbr,
        baseline_start, baseline_end, min_years,
    )
    baseline_period_str = f"{baseline_start}–{baseline_end}" if baseline_available else None

    aoi_anomaly: float | None = None
    if aoi_mean is not None and baseline_available and baseline_mean is not None:
        aoi_anomaly = aoi_mean - baseline_mean

    # Apply anomaly uniformly to all valid pixels in the raster
    if baseline_available and baseline_mean is not None:
        anom_data = np.where(valid_mask, data_25830 - baseline_mean, _COG_NODATA).astype(
            np.float32
        )
    else:
        anom_data = np.full_like(data_25830, _COG_NODATA)

    # ── Write raw COG ──────────────────────────────────────────────────────────
    stem = f"{variable}_{source_abbr}_monthly_{period}_composite"
    cog_path = output_dir / f"{stem}.tif"
    _write_cog(data_25830, transform_25830, _CRS_ANALYSIS, _COG_NODATA, cog_path)
    logger.info("[%s] COG written: %s", period, cog_path.name)

    # ── Write anomaly COG ──────────────────────────────────────────────────────
    anom_stem = f"{variable}_anom_{source_abbr}_monthly_{period}_composite"
    anom_path = output_dir / f"{anom_stem}.tif"
    _write_cog(anom_data, transform_25830, _CRS_ANALYSIS, _COG_NODATA, anom_path)
    logger.info("[%s] Anomaly COG written: %s", period, anom_path.name)

    # ── Write JSON sidecar ─────────────────────────────────────────────────────
    _write_sidecar(
        cog_path,
        variable=variable,
        source_name=source_abbr,
        period=period,
        units=adapter.UNITS,
        resolution_km=adapter.RESOLUTION_KM,
        aoi_mean=aoi_mean,
        aoi_std=aoi_std,
        aoi_anomaly=aoi_anomaly,
        baseline_period=baseline_period_str,
        baseline_mean=baseline_mean,
        baseline_available=baseline_available,
        n_valid_pixels=result.n_valid_pixels,
        n_aoi_pixels=n_aoi_pixels,
        adapter_description=adapter.DESCRIPTION,
    )

    # ── Append to Parquet time-series ─────────────────────────────────────────
    ts_row = {
        "period": period,
        "variable": variable,
        "source": source_abbr,
        "unit": adapter.UNITS,
        "aoi_mean": aoi_mean,
        "aoi_std": aoi_std,
        "aoi_anomaly": aoi_anomaly,
        "baseline_period": baseline_period_str,
        "baseline_mean": baseline_mean,
        "baseline_available": baseline_available,
        "n_valid_pixels": result.n_valid_pixels,
        "n_aoi_pixels": n_aoi_pixels,
        "computed_at": datetime.now(timezone.utc).isoformat(),
    }
    _append_to_ts(ts_row, ts_path)

    logger.info(
        "[%s] %s/%s — AOI mean: %.2f %s, anomaly: %s",
        period,
        variable,
        source_abbr,
        aoi_mean if aoi_mean is not None else float("nan"),
        adapter.UNITS,
        f"{aoi_anomaly:+.2f}" if aoi_anomaly is not None else "n/a (baseline not ready)",
    )

    return {"cog": cog_path, "cog_anom": anom_path, "parquet": ts_path}


# ── Public API ─────────────────────────────────────────────────────────────────


def process_precip_month(
    period: str,
    source_name: str,
    config: dict[str, Any],
) -> dict[str, Path]:
    """
    Process one month of precipitation data.

    Parameters
    ----------
    period : str
        YYYY-MM format.
    source_name : str
        One of 'era5land', 'chirps', 'aemet'.
    config : dict
        Loaded config.yaml.
    """
    adapter = _get_adapter("precip", source_name)
    ts_path = _ts_path("precip", source_name)
    return _process_month(period, adapter, _PROCESSED_PRECIP, ts_path, config)


def process_sm_month(
    period: str,
    source_name: str,
    config: dict[str, Any],
) -> dict[str, Path]:
    """
    Process one month of soil moisture data.

    Parameters
    ----------
    period : str
        YYYY-MM format.
    source_name : str
        One of 'era5land', 'smap', 'smos'.
    config : dict
        Loaded config.yaml.
    """
    adapter = _get_adapter("sm", source_name)
    ts_path = _ts_path("sm", source_name)
    return _process_month(period, adapter, _PROCESSED_SM, ts_path, config)


# ── Batch runner ───────────────────────────────────────────────────────────────


def _iter_months(start: str, end: str) -> list[str]:
    return [str(p) for p in pd.period_range(start=start, end=end, freq="M")]


def run(
    start: str,
    end: str,
    config: dict[str, Any],
    *,
    product: str = "all",
    precip_source: str = "era5land",
    sm_source: str = "era5land",
) -> dict[str, dict[str, dict[str, Path]]]:
    """
    Process all months in [start, end] inclusive for the requested products.

    Parameters
    ----------
    start, end : str
        Date range as YYYY-MM.
    config : dict
        Loaded config.yaml.
    product : str
        'precip', 'sm', or 'all'.
    precip_source, sm_source : str
        Source adapters to use.

    Returns
    -------
    dict
        ``{variable: {period: {output_key: Path}}}``
    """
    months = _iter_months(start, end)
    logger.info(
        "Climate ingest: product=%s, months=%d (%s→%s)", product, len(months), start, end
    )
    results: dict[str, dict[str, dict[str, Path]]] = {}

    if product in ("precip", "all"):
        results["precip"] = {}
        logger.info("Precipitation source: %s", precip_source)
        for period in months:
            try:
                out = process_precip_month(period, precip_source, config)
                if out:
                    results["precip"][period] = out
            except Exception:
                logger.exception("Failed precip for %s", period)

    if product in ("sm", "all"):
        results["sm"] = {}
        logger.info("Soil moisture source: %s", sm_source)
        for period in months:
            try:
                out = process_sm_month(period, sm_source, config)
                if out:
                    results["sm"][period] = out
            except Exception:
                logger.exception("Failed soil moisture for %s", period)

    for var, var_results in results.items():
        total = len(_iter_months(start, end))
        logger.info(
            "%s complete: %d/%d months succeeded", var, len(var_results), total
        )

    return results


# ── CLI ────────────────────────────────────────────────────────────────────────


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m palmeral.ingest.climate",
        description=(
            "Fetch and process monthly climate context layers "
            "(precipitation and/or soil moisture) for the Palmeral AOI."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  %(prog)s --product precip --start 2024-06 --precip-source era5land\n"
            "  %(prog)s --product precip --start 2024-01 --end 2024-12 --precip-source chirps\n"
            "  %(prog)s --product sm --start 2024-06 --sm-source era5land\n"
            "  %(prog)s --product all --start 2024-01 --end 2024-12\n"
            "  %(prog)s --product precip --start 1991-01 --end 2020-12  # baseline backfill"
        ),
    )
    parser.add_argument("--start", required=True, metavar="YYYY-MM", help="Start period.")
    parser.add_argument(
        "--end",
        default=None,
        metavar="YYYY-MM",
        help="End period (defaults to --start for a single month).",
    )
    parser.add_argument(
        "--product",
        choices=["precip", "sm", "all"],
        default="all",
        help="Which product(s) to process (default: all).",
    )
    parser.add_argument(
        "--precip-source",
        dest="precip_source",
        choices=list(PRECIP_SOURCES),
        default="era5land",
        metavar="SOURCE",
        help=f"Precipitation source. Choices: {list(PRECIP_SOURCES)} (default: era5land).",
    )
    parser.add_argument(
        "--sm-source",
        dest="sm_source",
        choices=list(SM_SOURCES),
        default="era5land",
        metavar="SOURCE",
        help=f"Soil moisture source. Choices: {list(SM_SOURCES)} (default: era5land).",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=_ROOT / "config" / "config.yaml",
        metavar="PATH",
        help="Override the config file path.",
    )
    parser.add_argument("--verbose", "-v", action="store_true", help="Enable DEBUG logging.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    """CLI entry point."""
    args = _parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-8s %(name)s — %(message)s",
        datefmt="%H:%M:%S",
    )

    if not args.config.exists():
        logger.error("Config not found: %s", args.config)
        sys.exit(1)

    with args.config.open() as fh:
        config = yaml.safe_load(fh)

    end = args.end or args.start
    run(
        args.start,
        end,
        config,
        product=args.product,
        precip_source=args.precip_source,
        sm_source=args.sm_source,
    )


if __name__ == "__main__":
    main()
