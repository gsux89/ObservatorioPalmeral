"""
palmeral.indicators.ndwi
========================
Compute per-huerto NDWI statistics (IEH) from monthly Sentinel-2 composite COGs.

IEH — Índice de Estrés Hídrico
Proxy variable: NDWI = (B03 - B08) / (B03 + B08)  (McFeeters 1996)
Source:         Sentinel-2 L2A monthly median composite

Interpretation
--------------
NDWI measures the proportion of canopy reflectance in the green band
relative to NIR.  In vegetated areas, negative NDWI values indicate water
stress: the canopy is reflecting more NIR than green, consistent with
reduced leaf water content.  Healthy, well-irrigated palm canopies typically
show NDWI in the range [−0.1, 0.3]; drought-stressed palms drop below −0.3.

Data flow
---------
data/processed/ndwi/ndwi_s2_monthly_{YYYY-MM}_composite.tif
    → zonal statistics per huerto   (rasterstats / palmeral.indicators.zonal)
    → data/processed/ndwi/ndwi_s2_monthly_{YYYY-MM}_huerto.gpkg
    → data/processed/timeseries/timeseries_ndwi_s2_monthly_huerto.parquet

CLI
---
    python -m palmeral.indicators.ndwi --period 2024-06
    python -m palmeral.indicators.ndwi --start 2024-01 --end 2024-12
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd
import yaml

from palmeral.indicators.timeseries import (
    append_monthly,
    load_timeseries,
    timeseries_path,
)
from palmeral.indicators.zonal import zonal_stats_from_cog
from palmeral.schemas import DataSource, IndicatorCode, UnitType

logger = logging.getLogger(__name__)

_ROOT = Path(__file__).resolve().parents[2]
_COMPOSITE_DIR = _ROOT / "data" / "processed" / "ndwi"
_OUTPUT_DIR = _ROOT / "data" / "processed" / "ndwi"
_HUERTOS_PATH = _ROOT / "data" / "raw" / "ancillary" / "huertos_palmeral.gpkg"
_TIMESERIES_PATH = timeseries_path("ndwi", "s2")

_INDICATOR = IndicatorCode.IEH
_SOURCE = DataSource.sentinel2
_UNIT_ID_COL = "huerto_id"
_NODATA = -9_999.0
_MIN_VALID_PIXELS = 5
_MIN_PERIODS_FOR_NORMALIZATION = 12


# ── Helpers ───────────────────────────────────────────────────────────────────


def _composite_path(period: str) -> Path:
    return _COMPOSITE_DIR / f"ndwi_s2_monthly_{period}_composite.tif"


def _output_gpkg(period: str) -> Path:
    return _OUTPUT_DIR / f"ndwi_s2_monthly_{period}_huerto.gpkg"


def _load_huertos() -> gpd.GeoDataFrame:
    if not _HUERTOS_PATH.exists():
        logger.warning(
            "Huerto layer not found at %s — no zonal statistics can be computed.",
            _HUERTOS_PATH,
        )
        return gpd.GeoDataFrame()
    gdf = gpd.read_file(_HUERTOS_PATH)
    if _UNIT_ID_COL not in gdf.columns:
        logger.warning(
            "Column '%s' missing from huerto layer; generating fallback IDs.",
            _UNIT_ID_COL,
        )
        gdf[_UNIT_ID_COL] = [f"HRT-{i + 1:04d}" for i in range(len(gdf))]
    return gdf


def _load_sidecar(composite_path: Path) -> dict[str, Any]:
    sidecar = composite_path.with_suffix(".json")
    if sidecar.exists():
        with sidecar.open() as fh:
            return json.load(fh)
    return {}


def _compute_uncertainty(n_valid: int, n_total: int, cloud_fraction: float) -> float:
    coverage = n_valid / n_total if n_total > 0 else 0.0
    return float(min(1.0, 0.5 * cloud_fraction + 0.5 * (1.0 - coverage)))


def _compute_normalized(
    value: float, unit_id: str, ts: pd.DataFrame
) -> float | None:
    if ts.empty:
        return None
    unit_ts = ts[ts["unit_id"] == unit_id]["value"].dropna()
    if len(unit_ts) < _MIN_PERIODS_FOR_NORMALIZATION:
        return None
    lo, hi = unit_ts.min(), unit_ts.max()
    if hi == lo:
        return None
    return float(min(1.0, max(0.0, (value - lo) / (hi - lo))))


# ── Core computation ──────────────────────────────────────────────────────────


def compute_huerto_stats(period: str, config: dict[str, Any]) -> dict[str, Path]:
    """
    Compute per-huerto NDWI statistics for one calendar month.

    Parameters
    ----------
    period : str
        Month in YYYY-MM format.
    config : dict
        Loaded config.yaml.

    Returns
    -------
    dict[str, Path]
        ``{'gpkg': Path, 'parquet': Path}`` or empty dict if inputs are unavailable.
    """
    composite = _composite_path(period)
    if not composite.exists():
        logger.warning("NDWI composite not found for %s: %s", period, composite)
        return {}

    huertos = _load_huertos()
    if huertos.empty:
        return {}

    logger.info("[%s] Computing NDWI zonal stats over %d huertos", period, len(huertos))

    sidecar = _load_sidecar(composite)
    cloud_fraction = sidecar.get("cloud_cover_composite_pct", 0.0) / 100.0
    n_scenes = sidecar.get("n_scenes_used", None)

    stats_df = zonal_stats_from_cog(
        composite,
        huertos,
        nodata=_NODATA,
        unit_id_col=_UNIT_ID_COL,
    )

    existing_ts = load_timeseries(_TIMESERIES_PATH)

    records = []
    for _, row in stats_df.iterrows():
        n_valid = int(row["n_valid_pixels"])
        n_total = int(row["n_total_pixels"])
        mean_val = row["mean"]

        if mean_val is None or n_valid == 0:
            mean_val = float("nan")

        uncertainty = _compute_uncertainty(n_valid, n_total, cloud_fraction)
        value_norm = (
            _compute_normalized(mean_val, row["unit_id"], existing_ts)
            if not pd.isna(mean_val)
            else None
        )

        records.append(
            {
                "unit_id": row["unit_id"],
                "unit_type": UnitType.huerto.value,
                "indicator_code": _INDICATOR.value,
                "period": period,
                "value": mean_val,
                "value_normalized": value_norm,
                "n_valid_pixels": n_valid,
                "cloud_fraction": cloud_fraction,
                "uncertainty": uncertainty,
                "source": _SOURCE.value,
                "n_scenes": n_scenes,
                "computed_at": datetime.now(timezone.utc).isoformat(),
                "is_reliable": n_valid >= _MIN_VALID_PIXELS and uncertainty <= 0.7,
                "ndwi_median": row["median"],
                "ndwi_std": row["std"],
                "ndwi_min": row["min"],
                "ndwi_max": row["max"],
                "n_total_pixels": n_total,
            }
        )

    records_df = pd.DataFrame(records)

    gpkg_path = _output_gpkg(period)
    gpkg_path.parent.mkdir(parents=True, exist_ok=True)
    out_gdf = huertos[[_UNIT_ID_COL, "geometry"]].merge(
        records_df, left_on=_UNIT_ID_COL, right_on="unit_id", how="left"
    )
    out_gdf.to_file(gpkg_path, driver="GPKG", layer=f"ndwi_s2_{period}")
    logger.info("[%s] GeoPackage written: %s", period, gpkg_path.name)

    ts_cols = [
        "unit_id", "unit_type", "indicator_code", "period",
        "value", "value_normalized", "n_valid_pixels", "cloud_fraction",
        "uncertainty", "source", "n_scenes", "computed_at", "is_reliable",
    ]
    append_monthly(records_df[ts_cols], _TIMESERIES_PATH)

    n_reliable = records_df["is_reliable"].sum()
    logger.info("[%s] Done — %d/%d huertos reliable", period, n_reliable, len(records_df))

    return {"gpkg": gpkg_path, "parquet": _TIMESERIES_PATH}


# ── Batch runner ──────────────────────────────────────────────────────────────


def _iter_months(start: str, end: str) -> list[str]:
    return [str(p) for p in pd.period_range(start=start, end=end, freq="M")]


def run(start: str, end: str, config: dict[str, Any]) -> dict[str, dict[str, Path]]:
    """Process all months in [start, end] inclusive."""
    months = _iter_months(start, end)
    logger.info("Processing NDWI for %d months: %s → %s", len(months), start, end)

    results: dict[str, dict[str, Path]] = {}
    for period in months:
        try:
            outputs = compute_huerto_stats(period, config)
            if outputs:
                results[period] = outputs
        except Exception:
            logger.exception("Failed to process NDWI for %s", period)

    logger.info("NDWI batch complete: %d/%d months succeeded", len(results), len(months))
    return results


# ── CLI ───────────────────────────────────────────────────────────────────────


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m palmeral.indicators.ndwi",
        description="Compute per-huerto NDWI (IEH) from monthly S2 composite COGs.",
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--period", metavar="YYYY-MM")
    group.add_argument("--start", metavar="YYYY-MM")
    parser.add_argument("--end", metavar="YYYY-MM", default=None)
    parser.add_argument(
        "--config",
        type=Path,
        default=_ROOT / "config" / "config.yaml",
        metavar="PATH",
    )
    parser.add_argument("--verbose", "-v", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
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

    if args.period:
        outputs = compute_huerto_stats(args.period, config)
        if not outputs:
            sys.exit(1)
    else:
        if not args.end:
            logger.error("--end required with --start")
            sys.exit(1)
        run(args.start, args.end, config)


if __name__ == "__main__":
    main()
