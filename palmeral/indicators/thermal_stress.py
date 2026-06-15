"""
palmeral.indicators.thermal_stress
====================================
Compute IET — Índice de Estrés Térmico — for every huerto in a month.

IET measures heat stress by combining two temperature signals:

  1. LST spatial anomaly  — how much hotter is THIS huerto vs. the AOI mean
                            in the current period (identifies heat islands)
  2. LST temporal anomaly — how much hotter is THIS huerto vs. its own 36-month
                            historical baseline (identifies unusual heat events)

Range: [0, 1].  Higher = hotter / more thermally stressed.

Formula
-------
Both components are one-sided (stress is only from *excess* heat, not cold)::

    lst_spatial_anom  = LST_huerto − mean(LST_all_valid_huertos)  [°C]
    spatial_score     = clip(lst_spatial_anom  / spatial_scale,   0, 1)

    temporal_score    = clip(lst_temporal_anom / temporal_scale,  0, 1)

    IET = w_spatial · spatial_score + w_temporal · temporal_score

The spatial anomaly is computed fresh each period across all huertos that
have at least one valid LST pixel.  It is zero-mean by construction across
the set of valid huertos.

The temporal anomaly is taken from the ``value`` column in the LST indicator
time-series (already computed by ``palmeral.indicators.lst`` and stored as
``data/processed/timeseries/timeseries_lst_l89_monthly_huerto.parquet``).

Fallback behaviour
------------------
If the temporal baseline is unavailable for a huerto (< ``temporal_baseline_min_periods``
months of history), the temporal weight is reassigned entirely to the spatial
component: IET = ``fallback_spatial_weight`` × spatial_score.

Landsat resolution note
-----------------------
LST from Landsat ST_B10 is resampled by USGS from native 100 m to 30 m; true
resolution is ~100 m.  Small huertos (< 30 × 30 m) may have 0 strict-overlap
pixels.  The ``all_touched=True`` option is available in ``palmeral.indicators.lst``
for these cases.  A min_valid_pixels threshold of 1 is used here (see
``config/indicators.yaml``).

Inputs consumed
---------------
*  LST composite COG      → data/processed/lst/lst_l89_monthly_{period}_composite.tif
*  LST time-series Parquet → data/processed/timeseries/timeseries_lst_l89_monthly_huerto.parquet

Outputs written
---------------
*  data/outputs/indicators/IET_{period}_huertos.gpkg
*  data/outputs/indicators/IET_{period}_huertos.parquet

CLI
---
    python -m palmeral.indicators.thermal_stress --period 2024-06
    python -m palmeral.indicators.thermal_stress --start 2024-01 --end 2024-12
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
import yaml

from palmeral.indicators._formula import (
    clip_01,
    compute_uncertainty,
    load_indicators_config,
    redistribute_weights,
    validate_weights,
)
from palmeral.indicators.timeseries import load_timeseries, timeseries_path
from palmeral.indicators.zonal import zonal_stats_from_cog
from palmeral.schemas import DataSource, IndicatorCode, IndicatorRecord, UnitType

logger = logging.getLogger(__name__)

_ROOT = Path(__file__).resolve().parents[2]
_INDICATOR = IndicatorCode.IET
_HUERTOS_PATH = _ROOT / "data" / "raw" / "ancillary" / "huertos_palmeral.gpkg"
_LST_TS_PATH = timeseries_path("lst", "l89")
_OUTPUTS_DIR = _ROOT / "data" / "outputs" / "indicators"
_OUTPUT_CRS = "EPSG:4326"
_UNIT_ID_COL = "huerto_id"


# ── Data loaders ──────────────────────────────────────────────────────────────


def _load_huertos() -> gpd.GeoDataFrame:
    if not _HUERTOS_PATH.exists():
        logger.warning("Huerto layer not found at %s — IET cannot be computed.", _HUERTOS_PATH)
        return gpd.GeoDataFrame()
    gdf = gpd.read_file(_HUERTOS_PATH)
    if _UNIT_ID_COL not in gdf.columns:
        gdf[_UNIT_ID_COL] = [f"HRT-{i + 1:04d}" for i in range(len(gdf))]
    return gdf


def _load_lst_stats(period: str, huertos: gpd.GeoDataFrame) -> pd.DataFrame | None:
    """
    Load per-huerto LST mean (°C absolute) from the monthly composite COG.

    Returns a DataFrame indexed by unit_id with columns from zonal_stats_from_cog,
    or None if the COG does not exist.
    """
    cog = _ROOT / "data" / "processed" / "lst" / f"lst_l89_monthly_{period}_composite.tif"
    if not cog.exists():
        logger.warning("LST composite COG not found: %s", cog)
        return None
    try:
        df = zonal_stats_from_cog(cog, huertos, unit_id_col=_UNIT_ID_COL)
        return df.set_index("unit_id")
    except Exception:
        logger.exception("Failed LST zonal stats for %s", period)
        return None


def _load_temporal_anomaly(period: str, ts: pd.DataFrame) -> pd.Series:
    """
    Extract LST temporal anomaly per huerto from the pre-computed time-series.

    The ``value`` column in the LST Parquet is the anomaly vs. the 36-month
    rolling baseline (computed by ``palmeral.indicators.lst``).

    Returns a Series indexed by unit_id; NaN for huertos without a baseline.
    """
    if ts.empty:
        return pd.Series(dtype=float)
    row = ts[ts["period"] == period][["unit_id", "value"]].set_index("unit_id")
    return row["value"]


# ── Scoring ───────────────────────────────────────────────────────────────────


def _compute_spatial_anomalies(lst_stats: pd.DataFrame) -> pd.Series:
    """
    Compute the spatial LST anomaly for each huerto: huerto_LST − AOI_mean_LST.

    Only huertos with at least one valid pixel contribute to the AOI mean.
    Returns a Series indexed by unit_id (NaN for huertos with 0 valid pixels).
    """
    valid = lst_stats[lst_stats["n_valid_pixels"] > 0]["mean"].dropna()
    if valid.empty:
        return pd.Series(dtype=float)
    aoi_mean = float(valid.mean())
    return lst_stats["mean"] - aoi_mean


def _score_row(
    spatial_anom: float | None,
    temporal_anom: float | None,
    *,
    n_valid: int,
    weights: dict[str, float],
    cfg: dict,
    fallback_spatial_weight: float,
) -> dict[str, Any]:
    """
    Compute IET scores for one huerto row.

    Only positive anomalies (excess heat) contribute to thermal stress.
    Cold anomalies yield a score of 0, not negative stress.
    """
    thr = cfg["thresholds"]

    # 1. Spatial score: huerto hotter than AOI mean → stress; cooler → 0.
    #    clip(spatial_anom / spatial_scale, 0, 1)
    s_spatial = (
        clip_01(spatial_anom / thr["lst_spatial_scale"])
        if spatial_anom is not None
           and np.isfinite(spatial_anom)
           and thr["lst_spatial_scale"] > 0
        else None
    )

    # 2. Temporal score: huerto warmer than its 36-month baseline → stress.
    #    clip(temporal_anom / temporal_scale, 0, 1)
    s_temporal = (
        clip_01(temporal_anom / thr["lst_temporal_scale"])
        if temporal_anom is not None
           and np.isfinite(temporal_anom)
           and thr["lst_temporal_scale"] > 0
        else None
    )

    available = {
        "lst_spatial":  s_spatial  is not None,
        "lst_temporal": s_temporal is not None,
    }

    # When temporal baseline is absent, fall back to spatial-only IET.
    if not available["lst_temporal"]:
        if not available["lst_spatial"]:
            return {
                "iet": None,
                "s_spatial": None,
                "s_temporal": None,
                "baseline_available": False,
                "uncertainty": 1.0,
            }
        iet = clip_01(fallback_spatial_weight * s_spatial)
        # Uncertainty: temporal missing = its weight fraction of 0.8 penalty
        adj_w = redistribute_weights(weights, available)
        uncertainty = compute_uncertainty(weights, available, n_valid, cfg["min_valid_pixels"]["lst"])
        return {
            "iet": iet,
            "s_spatial": s_spatial,
            "s_temporal": None,
            "baseline_available": False,
            "uncertainty": uncertainty,
        }

    adj_w = redistribute_weights(weights, available)
    scores = {"lst_spatial": s_spatial, "lst_temporal": s_temporal}
    iet = clip_01(sum(adj_w[k] * v for k, v in scores.items() if v is not None))
    uncertainty = compute_uncertainty(weights, available, n_valid, cfg["min_valid_pixels"]["lst"])

    return {
        "iet": iet,
        "s_spatial": s_spatial,
        "s_temporal": s_temporal,
        "baseline_available": True,
        "uncertainty": uncertainty,
    }


# ── Core computation ──────────────────────────────────────────────────────────


def compute(
    period: str,
    huertos: gpd.GeoDataFrame,
    ind_config: dict,
) -> tuple[list[IndicatorRecord], pd.DataFrame]:
    """
    Compute IET for all huertos in *period*.

    Parameters
    ----------
    period : str
        YYYY-MM.
    huertos : gpd.GeoDataFrame
        Huerto polygons.
    ind_config : dict
        Loaded ``config/indicators.yaml``.
    """
    cfg = ind_config["thermal_stress"]
    weights = cfg["weights"]
    validate_weights(weights)
    fallback_w = float(cfg.get("fallback_spatial_weight", 1.0))

    # ── Load LST per-huerto (from COG) ────────────────────────────────────────
    lst_stats = _load_lst_stats(period, huertos)
    if lst_stats is None:
        logger.warning("[%s] No LST composite available for IET. Skipping.", period)
        return [], pd.DataFrame()

    # ── Spatial anomaly: huerto vs. AOI mean for this period ─────────────────
    spatial_anoms = _compute_spatial_anomalies(lst_stats)
    aoi_mean_lst = (
        float(lst_stats.loc[lst_stats["n_valid_pixels"] > 0, "mean"].mean())
        if not lst_stats.empty
        else None
    )
    logger.info(
        "[%s] LST AOI mean: %.1f °C across %d huertos with data",
        period,
        aoi_mean_lst if aoi_mean_lst is not None else float("nan"),
        int((lst_stats["n_valid_pixels"] > 0).sum()),
    )

    # ── Temporal anomaly: from pre-computed Parquet ───────────────────────────
    lst_ts = load_timeseries(_LST_TS_PATH)
    temporal_anoms = _load_temporal_anomaly(period, lst_ts)

    # ── Score each huerto ─────────────────────────────────────────────────────
    records: list[IndicatorRecord] = []
    rows: list[dict] = []

    for uid in huertos[_UNIT_ID_COL].astype(str).tolist():
        lst_row = lst_stats.loc[uid] if uid in lst_stats.index else None

        lst_mean   = float(lst_row["mean"]) if lst_row is not None and lst_row["mean"] is not None else None
        n_valid    = int(lst_row["n_valid_pixels"]) if lst_row is not None else 0

        spatial_a  = float(spatial_anoms[uid]) if uid in spatial_anoms.index \
                     and np.isfinite(spatial_anoms[uid]) else None
        temporal_a = float(temporal_anoms[uid]) if uid in temporal_anoms.index \
                     and np.isfinite(temporal_anoms[uid]) else None

        result = _score_row(
            spatial_a, temporal_a,
            n_valid=n_valid,
            weights=weights,
            cfg=cfg,
            fallback_spatial_weight=fallback_w,
        )

        iet = result["iet"]

        try:
            rec = IndicatorRecord(
                unit_id=uid,
                unit_type=UnitType.huerto,
                indicator_code=_INDICATOR,
                period=period,
                value=float(iet) if iet is not None else float("nan"),
                value_normalized=float(iet) if iet is not None else None,
                n_valid_pixels=n_valid,
                cloud_fraction=0.0,
                uncertainty=result["uncertainty"],
                source=DataSource.landsat89,
                n_scenes=None,
                computed_at=datetime.now(timezone.utc),
            )
            records.append(rec)
        except Exception as exc:
            logger.warning("IndicatorRecord validation failed for %s: %s", uid, exc)

        rows.append(
            {
                "unit_id": uid,
                "period": period,
                "indicator_code": _INDICATOR.value,
                "iet": iet,
                "value": float(iet) if iet is not None else float("nan"),
                "value_normalized": float(iet) if iet is not None else None,
                "s_lst_spatial": result["s_spatial"],
                "s_lst_temporal": result["s_temporal"],
                "lst_mean_c": lst_mean,
                "lst_spatial_anom_c": spatial_a,
                "lst_temporal_anom_c": temporal_a,
                "aoi_mean_lst_c": aoi_mean_lst,
                "baseline_available": result["baseline_available"],
                "n_valid_pixels": n_valid,
                "uncertainty": result["uncertainty"],
                "is_reliable": n_valid >= cfg["min_valid_pixels"]["lst"]
                               and result["uncertainty"] <= 0.7
                               and iet is not None,
                "weights_applied": str({k: round(v, 3) for k, v in weights.items()}),
                "computed_at": datetime.now(timezone.utc).isoformat(),
            }
        )

    n_reliable = sum(1 for r in rows if r.get("is_reliable"))
    n_with_baseline = sum(1 for r in rows if r.get("baseline_available"))
    logger.info(
        "[%s] IET — %d/%d with baseline, %d/%d reliable",
        period, n_with_baseline, len(rows), n_reliable, len(rows),
    )
    return records, pd.DataFrame(rows)


# ── Output writers ────────────────────────────────────────────────────────────


def write_outputs(
    result_df: pd.DataFrame,
    huertos: gpd.GeoDataFrame,
    period: str,
) -> dict[str, Path]:
    _OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)

    out_gdf = huertos[[_UNIT_ID_COL, "geometry"]].merge(
        result_df, left_on=_UNIT_ID_COL, right_on="unit_id", how="left"
    )
    if out_gdf.crs is None or out_gdf.crs.to_string() != _OUTPUT_CRS:
        out_gdf = out_gdf.to_crs(_OUTPUT_CRS)

    gpkg_path = _OUTPUTS_DIR / f"IET_{period}_huertos.gpkg"
    out_gdf.to_file(gpkg_path, driver="GPKG", layer=f"IET_{period}")
    logger.info("[%s] IET GeoPackage written: %s", period, gpkg_path.name)

    parquet_path = _OUTPUTS_DIR / f"IET_{period}_huertos.parquet"
    result_df.to_parquet(parquet_path, index=False, engine="pyarrow", compression="snappy")
    logger.info("[%s] IET Parquet written: %s", period, parquet_path.name)

    return {"gpkg": gpkg_path, "parquet": parquet_path}


# ── Batch runner ──────────────────────────────────────────────────────────────


def run(
    period: str,
    config: dict,
    ind_config: dict | None = None,
) -> dict[str, Path]:
    if ind_config is None:
        ind_config = load_indicators_config()
    huertos = _load_huertos()
    if huertos.empty:
        return {}
    _, result_df = compute(period, huertos, ind_config)
    if result_df.empty:
        return {}
    return write_outputs(result_df, huertos, period)


# ── CLI ───────────────────────────────────────────────────────────────────────


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m palmeral.indicators.thermal_stress",
        description="Compute IET (Índice de Estrés Térmico) per huerto.",
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--period", metavar="YYYY-MM")
    group.add_argument("--start",  metavar="YYYY-MM")
    parser.add_argument("--end",   metavar="YYYY-MM", default=None)
    parser.add_argument("--config",
        type=Path, default=_ROOT / "config" / "config.yaml", metavar="PATH")
    parser.add_argument("--indicators-config",
        type=Path, default=None, metavar="PATH")
    parser.add_argument("--verbose", "-v", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-8s %(name)s — %(message)s",
        datefmt="%H:%M:%S",
    )
    with args.config.open() as fh:
        config = yaml.safe_load(fh)
    ind_config = load_indicators_config(str(args.indicators_config) if args.indicators_config else None)

    periods = (
        [args.period] if args.period
        else [str(p) for p in pd.period_range(args.start, args.end or args.start, freq="M")]
    )
    for period in periods:
        try:
            run(period, config, ind_config)
        except Exception:
            logger.exception("IET failed for %s", period)
            if len(periods) == 1:
                sys.exit(1)


if __name__ == "__main__":
    main()
