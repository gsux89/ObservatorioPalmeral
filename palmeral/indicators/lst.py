"""
palmeral.indicators.lst
=======================
Compute per-huerto Land Surface Temperature statistics (IET) from monthly
Landsat 8/9 composite COGs.

IET — Índice de Estrés Térmico
Proxy variable: LST anomaly vs. 3-year rolling per-huerto baseline (°C)
Source:         Landsat 8/9 C2 L2 Band ST_B10, monthly median composite

Anomaly computation
-------------------
For each month and each huerto:
  1. Zonal mean LST (°C) from the monthly composite COG.
  2. Baseline mean: rolling mean of the preceding 36 months from the
     accumulated time-series, requiring at least 12 valid observations.
  3. anomaly = current_LST − baseline_mean

Positive anomaly → huerto is warmer than its historical norm (thermal stress).
Negative anomaly → cooler than historical norm.

baseline_available is False until at least 12 months of data exist for that
huerto.  In that case the ``anomaly`` column is NaN and IET cannot be
computed for those huertos.

Data flow
---------
data/processed/lst/lst_l89_monthly_{YYYY-MM}_composite.tif      ← absolute LST °C
    → zonal statistics per huerto
    → baseline anomaly vs. rolling 36-month per-huerto mean
    → data/processed/lst/lst_l89_monthly_{YYYY-MM}_huerto.gpkg
    → data/processed/timeseries/timeseries_lst_l89_monthly_huerto.parquet

Landsat caveats (see also palmeral.ingest.landsat_lst)
-------------------------------------------------------
* Spatial resolution: 30 m — huertos smaller than ~30 × 30 m may have 0
  valid pixels.  Use all_touched=True in that case (set in config).
* 16-day revisit; combined L8+L9 gives ~8-day effective revisit.  Monthly
  composites may be built from as few as 2 scenes — inspect n_scenes in the
  sidecar.
* ST_B10 is resampled from native 100 m to 30 m by USGS — true resolution
  is ~100 m.

CLI
---
    python -m palmeral.indicators.lst --period 2024-06
    python -m palmeral.indicators.lst --start 2024-01 --end 2024-12
    python -m palmeral.indicators.lst --start 2022-01 --end 2024-12 --all-touched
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
import numpy as np
import pandas as pd
import yaml

from palmeral.indicators.timeseries import (
    append_monthly,
    compute_rolling_baseline,
    load_timeseries,
    timeseries_path,
)
from palmeral.indicators.zonal import zonal_stats_from_cog
from palmeral.schemas import DataSource, IndicatorCode, UnitType

logger = logging.getLogger(__name__)

_ROOT = Path(__file__).resolve().parents[2]
_COMPOSITE_DIR = _ROOT / "data" / "processed" / "lst"
_OUTPUT_DIR = _ROOT / "data" / "processed" / "lst"
_HUERTOS_PATH = _ROOT / "data" / "raw" / "ancillary" / "huertos_palmeral.gpkg"
_TIMESERIES_PATH = timeseries_path("lst", "l89")

_INDICATOR = IndicatorCode.IET
_SOURCE = DataSource.landsat89
_UNIT_ID_COL = "huerto_id"
_NODATA = -9_999.0
_MIN_VALID_PIXELS = 1  # LST 30 m: even 1 pixel is informative
_MIN_PERIODS_FOR_BASELINE = 12
_BASELINE_WINDOW = 36
_MIN_PERIODS_FOR_NORMALIZATION = 12


# ── Helpers ───────────────────────────────────────────────────────────────────


def _composite_path(period: str) -> Path:
    return _COMPOSITE_DIR / f"lst_l89_monthly_{period}_composite.tif"


def _output_gpkg(period: str) -> Path:
    return _OUTPUT_DIR / f"lst_l89_monthly_{period}_huerto.gpkg"


def _load_huertos(all_touched: bool = False) -> gpd.GeoDataFrame:
    if not _HUERTOS_PATH.exists():
        logger.warning(
            "Huerto layer not found at %s — cannot compute LST zonal statistics.",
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
    """Rescale anomaly to [0, 1] using historical min/max for this huerto."""
    if ts.empty:
        return None
    unit_ts = ts[ts["unit_id"] == unit_id]["value"].dropna()
    if len(unit_ts) < _MIN_PERIODS_FOR_NORMALIZATION:
        return None
    lo, hi = unit_ts.min(), unit_ts.max()
    if hi == lo:
        return None
    return float(min(1.0, max(0.0, (value - lo) / (hi - lo))))


def _baseline_map(ts: pd.DataFrame, period: str) -> dict[str, tuple[float | None, float | None]]:
    """
    Compute rolling baseline (mean, std) per huerto for *period*.

    Parameters
    ----------
    ts : pd.DataFrame
        Full LST time-series loaded from Parquet (may be empty on first run).
    period : str
        The month being processed (YYYY-MM).

    Returns
    -------
    dict
        Maps unit_id → (baseline_mean, baseline_std).
        Values are None when insufficient historical observations exist.
    """
    if ts.empty:
        return {}

    # Use only observations *before* the current period to avoid data leakage
    past = ts[ts["period"] < period].copy()
    if past.empty:
        return {}

    past_with_baseline = compute_rolling_baseline(
        past,
        value_col="value",
        window_months=_BASELINE_WINDOW,
        min_periods=_MIN_PERIODS_FOR_BASELINE,
    )

    # Take the last row per unit (= the most recent baseline estimate)
    latest = past_with_baseline.sort_values("period").groupby("unit_id").last()

    result: dict[str, tuple[float | None, float | None]] = {}
    for unit_id, row in latest.iterrows():
        b_mean = row.get("baseline_mean")
        b_std = row.get("baseline_std")
        result[str(unit_id)] = (
            float(b_mean) if b_mean is not None and not np.isnan(b_mean) else None,
            float(b_std) if b_std is not None and not np.isnan(b_std) else None,
        )
    return result


# ── Core computation ──────────────────────────────────────────────────────────


def compute_huerto_stats(
    period: str,
    config: dict[str, Any],
    *,
    all_touched: bool = False,
) -> dict[str, Path]:
    """
    Compute per-huerto LST anomaly (IET) for one calendar month.

    Parameters
    ----------
    period : str
        Month in YYYY-MM format.
    config : dict
        Loaded config.yaml.
    all_touched : bool
        Pass True to include all pixels touching a polygon boundary.
        Recommended for small huertos at 30 m resolution.

    Returns
    -------
    dict[str, Path]
        ``{'gpkg': Path, 'parquet': Path}`` or empty dict if inputs unavailable.
    """
    composite = _composite_path(period)
    if not composite.exists():
        logger.warning("LST composite not found for %s: %s", period, composite)
        return {}

    huertos = _load_huertos()
    if huertos.empty:
        return {}

    logger.info("[%s] Computing LST zonal stats over %d huertos", period, len(huertos))

    sidecar = _load_sidecar(composite)
    cloud_fraction = sidecar.get("cloud_cover_composite_pct", 0.0) / 100.0
    n_scenes = sidecar.get("n_scenes_used", None)
    if n_scenes and n_scenes < 2:
        logger.warning(
            "[%s] Only %d scene(s) composited — LST values may be less representative.",
            period,
            n_scenes,
        )

    stats_df = zonal_stats_from_cog(
        composite,
        huertos,
        nodata=_NODATA,
        all_touched=all_touched,
        unit_id_col=_UNIT_ID_COL,
    )

    # Load existing time-series to derive per-huerto baselines
    existing_ts = load_timeseries(_TIMESERIES_PATH)
    baselines = _baseline_map(existing_ts, period)

    records = []
    for _, row in stats_df.iterrows():
        n_valid = int(row["n_valid_pixels"])
        n_total = int(row["n_total_pixels"])
        lst_mean = row["mean"]  # absolute °C

        if lst_mean is None or n_valid == 0:
            lst_mean = float("nan")

        unit_id = str(row["unit_id"])
        b_mean, b_std = baselines.get(unit_id, (None, None))

        # Anomaly: current LST − per-huerto rolling baseline mean
        if not np.isnan(lst_mean) and b_mean is not None:
            anomaly = float(lst_mean - b_mean)
            baseline_available = True
        else:
            anomaly = float("nan")
            baseline_available = False

        uncertainty = _compute_uncertainty(n_valid, n_total, cloud_fraction)

        # value in IndicatorRecord is the anomaly (the IET quantity),
        # NOT the raw LST; we store raw LST as lst_mean separately.
        value_for_indicator = anomaly if baseline_available else float("nan")
        value_norm = (
            _compute_normalized(value_for_indicator, unit_id, existing_ts)
            if baseline_available
            else None
        )

        records.append(
            {
                "unit_id": unit_id,
                "unit_type": UnitType.huerto.value,
                "indicator_code": _INDICATOR.value,
                "period": period,
                "value": value_for_indicator,   # IET = anomaly in °C
                "value_normalized": value_norm,
                "n_valid_pixels": n_valid,
                "cloud_fraction": cloud_fraction,
                "uncertainty": uncertainty,
                "source": _SOURCE.value,
                "n_scenes": n_scenes,
                "computed_at": datetime.now(timezone.utc).isoformat(),
                "is_reliable": (
                    n_valid >= _MIN_VALID_PIXELS
                    and uncertainty <= 0.7
                    and baseline_available
                ),
                # Extended columns for GeoPackage
                "lst_mean_c": float(lst_mean) if not np.isnan(lst_mean) else None,
                "lst_median_c": row["median"],
                "lst_std_c": row["std"],
                "lst_min_c": row["min"],
                "lst_max_c": row["max"],
                "baseline_mean_c": b_mean,
                "baseline_std_c": b_std,
                "baseline_available": baseline_available,
                "n_total_pixels": n_total,
            }
        )

    records_df = pd.DataFrame(records)

    # ── Write GeoPackage ──────────────────────────────────────────────────────
    gpkg_path = _output_gpkg(period)
    gpkg_path.parent.mkdir(parents=True, exist_ok=True)
    out_gdf = huertos[[_UNIT_ID_COL, "geometry"]].merge(
        records_df, left_on=_UNIT_ID_COL, right_on="unit_id", how="left"
    )
    out_gdf.to_file(gpkg_path, driver="GPKG", layer=f"lst_l89_{period}")
    logger.info("[%s] GeoPackage written: %s", period, gpkg_path.name)

    # ── Append to Parquet time-series ─────────────────────────────────────────
    ts_cols = [
        "unit_id", "unit_type", "indicator_code", "period",
        "value", "value_normalized", "n_valid_pixels", "cloud_fraction",
        "uncertainty", "source", "n_scenes", "computed_at", "is_reliable",
    ]
    append_monthly(records_df[ts_cols], _TIMESERIES_PATH)

    n_with_baseline = records_df["baseline_available"].sum()
    n_reliable = records_df["is_reliable"].sum()
    logger.info(
        "[%s] Done — baseline available: %d/%d huertos, reliable: %d/%d",
        period,
        n_with_baseline,
        len(records_df),
        n_reliable,
        len(records_df),
    )

    return {"gpkg": gpkg_path, "parquet": _TIMESERIES_PATH}


# ── Batch runner ──────────────────────────────────────────────────────────────


def _iter_months(start: str, end: str) -> list[str]:
    return [str(p) for p in pd.period_range(start=start, end=end, freq="M")]


def run(
    start: str,
    end: str,
    config: dict[str, Any],
    *,
    all_touched: bool = False,
) -> dict[str, dict[str, Path]]:
    """Process all months in [start, end] inclusive."""
    months = _iter_months(start, end)
    logger.info("Processing LST for %d months: %s → %s", len(months), start, end)

    results: dict[str, dict[str, Path]] = {}
    for period in months:
        try:
            outputs = compute_huerto_stats(period, config, all_touched=all_touched)
            if outputs:
                results[period] = outputs
        except Exception:
            logger.exception("Failed to process LST for %s", period)

    logger.info("LST batch complete: %d/%d months succeeded", len(results), len(months))
    return results


# ── CLI ───────────────────────────────────────────────────────────────────────


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m palmeral.indicators.lst",
        description="Compute per-huerto LST anomaly (IET) from Landsat 8/9 composite COGs.",
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--period", metavar="YYYY-MM")
    group.add_argument("--start", metavar="YYYY-MM")
    parser.add_argument("--end", metavar="YYYY-MM", default=None)
    parser.add_argument(
        "--all-touched",
        action="store_true",
        dest="all_touched",
        help=(
            "Include pixels touching polygon boundary (recommended for small "
            "huertos at 30 m resolution)."
        ),
    )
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
        outputs = compute_huerto_stats(
            args.period, config, all_touched=args.all_touched
        )
        if not outputs:
            sys.exit(1)
    else:
        if not args.end:
            logger.error("--end required with --start")
            sys.exit(1)
        run(args.start, args.end, config, all_touched=args.all_touched)


if __name__ == "__main__":
    main()
