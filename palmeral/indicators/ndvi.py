"""
palmeral.indicators.ndvi
========================
Compute per-huerto NDVI statistics (IVP) from monthly Sentinel-2 composite COGs.

IVP — Índice de Vitalidad de la Palmera
Proxy variable: NDVI = (B08 - B04) / (B08 + B04)
Source:         Sentinel-2 L2A monthly median composite

Data flow
---------
data/processed/ndvi/ndvi_s2_monthly_{YYYY-MM}_composite.tif
    → zonal statistics per huerto   (rasterstats / palmeral.indicators.zonal)
    → data/processed/ndvi/ndvi_s2_monthly_{YYYY-MM}_huerto.gpkg
    → data/processed/timeseries/timeseries_ndvi_s2_monthly_huerto.parquet

The GeoPackage contains the full huerto geometry joined to the monthly
statistics, ready for QGIS inspection and API serving.  The Parquet file
accumulates all months for trend analysis.

Quality flags
-------------
``is_reliable = False`` when n_valid_pixels < 5 (too few pixels to trust
the zonal mean) or when cloud_fraction > 0.7 (derived from the COG sidecar).

value_normalized
----------------
Rescaled to [0, 1] using the min/max from the accumulated time-series for
each huerto.  None until at least 12 months of data exist for that huerto.

CLI
---
    python -m palmeral.indicators.ndvi --period 2024-06
    python -m palmeral.indicators.ndvi --start 2024-01 --end 2024-12
    python -m palmeral.indicators.ndvi --start 2024-01 --end 2024-12 \\
        --config config/config.local.yaml --verbose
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
_COMPOSITE_DIR = _ROOT / "data" / "processed" / "ndvi"
_OUTPUT_DIR = _ROOT / "data" / "processed" / "ndvi"
_HUERTOS_PATH = _ROOT / "data" / "raw" / "ancillary" / "huertos_palmeral.gpkg"
_TIMESERIES_PATH = timeseries_path("ndvi", "s2")

_INDICATOR = IndicatorCode.IVP
_SOURCE = DataSource.sentinel2
_VARIABLE = "ndvi"
_SOURCE_ABBR = "s2"
_UNIT_ID_COL = "huerto_id"
_NODATA = -9_999.0
_MIN_VALID_PIXELS = 5
_MIN_PERIODS_FOR_NORMALIZATION = 12


# ── Helpers ───────────────────────────────────────────────────────────────────


def _composite_path(period: str) -> Path:
    return _COMPOSITE_DIR / f"ndvi_s2_monthly_{period}_composite.tif"


def _output_gpkg(period: str) -> Path:
    return _OUTPUT_DIR / f"ndvi_s2_monthly_{period}_huerto.gpkg"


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
    """
    Simple uncertainty score in [0, 1].

    Combines pixel coverage (how much of the huerto is unmasked) with the
    composite-level cloud fraction reported in the sidecar.
    """
    coverage = n_valid / n_total if n_total > 0 else 0.0
    coverage_penalty = 1.0 - coverage
    return float(min(1.0, 0.5 * cloud_fraction + 0.5 * coverage_penalty))


def _compute_normalized(
    value: float, unit_id: str, ts: pd.DataFrame
) -> float | None:
    """
    Rescale *value* to [0, 1] using the historical min/max for this huerto.

    Returns None if the huerto has fewer than _MIN_PERIODS_FOR_NORMALIZATION
    observations in the time-series.
    """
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
    Compute per-huerto NDVI statistics for one calendar month.

    Parameters
    ----------
    period : str
        Month in YYYY-MM format (e.g. '2024-06').
    config : dict
        Loaded config.yaml as a dict (only ``paths`` overrides are used here;
        everything else relies on module-level defaults derived from _ROOT).

    Returns
    -------
    dict[str, Path]
        ``{'gpkg': Path, 'parquet': Path}`` for the outputs written.
        Empty dict if the composite COG or the huerto layer is unavailable.
    """
    composite = _composite_path(period)
    if not composite.exists():
        logger.warning("NDVI composite not found for %s: %s", period, composite)
        return {}

    huertos = _load_huertos()
    if huertos.empty:
        return {}

    logger.info("[%s] Computing NDVI zonal stats over %d huertos", period, len(huertos))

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
                # Extended zonal stats kept for the GeoPackage
                "ndvi_median": row["median"],
                "ndvi_std": row["std"],
                "ndvi_min": row["min"],
                "ndvi_max": row["max"],
                "n_total_pixels": n_total,
            }
        )

    records_df = pd.DataFrame(records)

    # ── Write GeoPackage (geometry + stats) ───────────────────────────────────
    gpkg_path = _output_gpkg(period)
    gpkg_path.parent.mkdir(parents=True, exist_ok=True)

    out_gdf = huertos[[_UNIT_ID_COL, "geometry"]].merge(
        records_df, left_on=_UNIT_ID_COL, right_on="unit_id", how="left"
    )
    out_gdf.to_file(gpkg_path, driver="GPKG", layer=f"ndvi_s2_{period}")
    logger.info("[%s] GeoPackage written: %s", period, gpkg_path.name)

    # ── Append to long-format Parquet time-series ─────────────────────────────
    ts_cols = [
        "unit_id", "unit_type", "indicator_code", "period",
        "value", "value_normalized", "n_valid_pixels", "cloud_fraction",
        "uncertainty", "source", "n_scenes", "computed_at", "is_reliable",
    ]
    append_monthly(records_df[ts_cols], _TIMESERIES_PATH)

    n_reliable = records_df["is_reliable"].sum()
    logger.info(
        "[%s] Done — %d/%d huertos reliable",
        period,
        n_reliable,
        len(records_df),
    )

    return {"gpkg": gpkg_path, "parquet": _TIMESERIES_PATH}


# ── Batch runner ──────────────────────────────────────────────────────────────


def _iter_months(start: str, end: str) -> list[str]:
    periods = pd.period_range(start=start, end=end, freq="M")
    return [str(p) for p in periods]


def run(
    start: str,
    end: str,
    config: dict[str, Any],
) -> dict[str, dict[str, Path]]:
    """
    Process all months in [start, end] inclusive.

    Parameters
    ----------
    start, end : str
        Period range in YYYY-MM format.
    config : dict
        Loaded config.yaml.

    Returns
    -------
    dict[str, dict[str, Path]]
        Mapping of period → output paths dict.
    """
    months = _iter_months(start, end)
    logger.info("Processing NDVI for %d months: %s → %s", len(months), start, end)

    results: dict[str, dict[str, Path]] = {}
    for period in months:
        try:
            outputs = compute_huerto_stats(period, config)
            if outputs:
                results[period] = outputs
        except Exception:
            logger.exception("Failed to process NDVI for %s", period)

    logger.info("NDVI batch complete: %d/%d months succeeded", len(results), len(months))
    return results


# ── CLI ───────────────────────────────────────────────────────────────────────


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m palmeral.indicators.ndvi",
        description="Compute per-huerto NDVI (IVP) from monthly S2 composite COGs.",
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--period", metavar="YYYY-MM", help="Single period to process.")
    group.add_argument("--start", metavar="YYYY-MM", help="Start of period range.")
    parser.add_argument(
        "--end",
        metavar="YYYY-MM",
        default=None,
        help="End of period range (required with --start).",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=_ROOT / "config" / "config.yaml",
        metavar="PATH",
        help="Override the config file path.",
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
            logger.warning("No output produced for %s", args.period)
            sys.exit(1)
    else:
        if not args.end:
            logger.error("--end is required when --start is specified")
            sys.exit(1)
        run(args.start, args.end, config)


if __name__ == "__main__":
    main()
