"""
palmeral.indicators.vitality
============================
Compute IVP — Índice de Vitalidad del Palmeral — for every huerto in a month.

IVP measures overall palm-canopy health by combining three signals:

  1. NDVI level        — how green and photosynthetically active is the canopy now?
  2. NDVI anomaly      — is it greener or drier than its own 36-month average?
  3. NDMI              — how well-hydrated are the leaves (SWIR moisture index)?

Range: [0, 1].  Higher = healthier.

Formula
-------
Each component is mapped to a score in [0, 1] using the thresholds in
config/indicators.yaml, then combined with configurable weights::

    ndvi_level_score = clip((NDVI − ndvi_min) / (ndvi_max − ndvi_min), 0, 1)

    ndvi_anom_score  = clip(Δ_NDVI / (2 · anomaly_scale) + 0.5, 0, 1)
                       # 0.5 when anomaly = 0 (neutral / on-baseline)

    ndmi_score       = clip((NDMI − ndmi_min) / (ndmi_max − ndmi_min), 0, 1)

    IVP = w_level · ndvi_level_score
        + w_anom  · ndvi_anom_score
        + w_ndmi  · ndmi_score

When the NDVI time-series has fewer than ``ndvi_anomaly_min_periods`` months,
the anomaly component weight is redistributed proportionally among the two
available components (level and NDMI) and uncertainty is raised.

Inputs consumed
---------------
*  NDVI composite COG  →  data/processed/ndvi/ndvi_s2_monthly_{period}_composite.tif
*  NDMI composite COG  →  data/processed/ndmi/ndmi_s2_monthly_{period}_composite.tif
*  NDVI time-series    →  data/processed/timeseries/timeseries_ndvi_s2_monthly_huerto.parquet

Outputs written
---------------
*  data/outputs/indicators/IVP_{period}_huertos.gpkg     (EPSG:4326, geometry + all columns)
*  data/outputs/indicators/IVP_{period}_huertos.parquet  (tabular, no geometry)

CLI
---
    python -m palmeral.indicators.vitality --period 2024-06
    python -m palmeral.indicators.vitality --start 2024-01 --end 2024-12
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
    normalize_anomaly,
    normalize_linear,
    redistribute_weights,
    validate_weights,
)
from palmeral.indicators.timeseries import load_timeseries, timeseries_path
from palmeral.indicators.zonal import zonal_stats_from_cog
from palmeral.schemas import DataSource, IndicatorCode, IndicatorRecord, UnitType

logger = logging.getLogger(__name__)

_ROOT = Path(__file__).resolve().parents[2]
_INDICATOR = IndicatorCode.IVP
_HUERTOS_PATH = _ROOT / "data" / "raw" / "ancillary" / "huertos_palmeral.gpkg"
_NDVI_TS_PATH = timeseries_path("ndvi", "s2")
_OUTPUTS_DIR = _ROOT / "data" / "outputs" / "indicators"
_OUTPUT_CRS = "EPSG:4326"
_UNIT_ID_COL = "huerto_id"


# ── Data loaders ──────────────────────────────────────────────────────────────


def _load_huertos() -> gpd.GeoDataFrame:
    if not _HUERTOS_PATH.exists():
        logger.warning("Huerto layer not found at %s — IVP cannot be computed.", _HUERTOS_PATH)
        return gpd.GeoDataFrame()
    gdf = gpd.read_file(_HUERTOS_PATH)
    if _UNIT_ID_COL not in gdf.columns:
        gdf[_UNIT_ID_COL] = [f"HRT-{i + 1:04d}" for i in range(len(gdf))]
        logger.warning("Column '%s' missing; generated fallback IDs.", _UNIT_ID_COL)
    return gdf


def _load_spectral(variable: str, period: str, huertos: gpd.GeoDataFrame) -> pd.DataFrame | None:
    """
    Load per-huerto zonal statistics from the monthly composite COG for *variable*.

    Returns a DataFrame indexed by unit_id, or None if the COG does not exist.
    """
    cog = _ROOT / "data" / "processed" / variable / f"{variable}_s2_monthly_{period}_composite.tif"
    if not cog.exists():
        logger.warning("Composite COG not found: %s", cog)
        return None
    try:
        df = zonal_stats_from_cog(cog, huertos, unit_id_col=_UNIT_ID_COL)
        return df.set_index("unit_id")
    except Exception:
        logger.exception("Failed zonal stats for %s / %s", variable, period)
        return None


def _load_ndvi_anomaly(period: str, ts: pd.DataFrame, window: int, min_periods: int) -> pd.Series:
    """
    Compute NDVI temporal anomaly per huerto: current_value − rolling_baseline_mean.

    Returns a Series indexed by unit_id.  Huertos without enough history get NaN.
    """
    if ts.empty:
        return pd.Series(dtype=float)

    past = ts[ts["period"] < period].copy()
    current = ts[ts["period"] == period][["unit_id", "value"]].set_index("unit_id")

    if past.empty or current.empty:
        return pd.Series(dtype=float)

    baseline = (
        past.sort_values("period")
        .groupby("unit_id")["value"]
        .apply(lambda s: s.tail(window).mean() if len(s) >= min_periods else float("nan"))
    )
    anomaly = current["value"] - baseline
    return anomaly


# ── Scoring ───────────────────────────────────────────────────────────────────


def _score_row(
    ndvi: float | None,
    ndvi_anom: float | None,
    ndmi: float | None,
    *,
    n_ndvi: int,
    n_ndmi: int,
    weights: dict[str, float],
    cfg: dict,
) -> dict[str, Any]:
    """
    Compute IVP scores for one huerto row.

    Returns a dict with all intermediate scores, the final IVP, and uncertainty.
    """
    thr = cfg["thresholds"]

    # ── Component scores (None when input is unavailable) ─────────────────────

    # 1. NDVI level: higher NDVI → healthier → higher score
    s_level = (
        normalize_linear(ndvi, thr["ndvi_min"], thr["ndvi_max"])
        if ndvi is not None and np.isfinite(ndvi)
        else None
    )

    # 2. NDVI anomaly: positive anomaly (greener than usual) → higher score.
    #    Neutral (anomaly ≈ 0) → score ≈ 0.5; maps ±anomaly_scale to [0.25, 0.75].
    s_anom = (
        normalize_anomaly(ndvi_anom, thr["ndvi_anomaly_scale"])
        if ndvi_anom is not None and np.isfinite(ndvi_anom)
        else None
    )

    # 3. NDMI: higher moisture → healthier → higher score
    s_ndmi = (
        normalize_linear(ndmi, thr["ndmi_min"], thr["ndmi_max"])
        if ndmi is not None and np.isfinite(ndmi)
        else None
    )

    available = {
        "ndvi_level":   s_level is not None,
        "ndvi_anomaly": s_anom  is not None,
        "ndmi":         s_ndmi  is not None,
    }
    adj_w = redistribute_weights(weights, available)

    if not adj_w:
        return {
            "ivp": None,
            "s_ndvi_level": None,
            "s_ndvi_anomaly": None,
            "s_ndmi": None,
            "uncertainty": 1.0,
        }

    scores = {"ndvi_level": s_level, "ndvi_anomaly": s_anom, "ndmi": s_ndmi}
    ivp = clip_01(sum(adj_w[k] * v for k, v in scores.items() if v is not None))

    min_pix = min(
        n_ndvi if s_level is not None else 0,
        n_ndmi if s_ndmi is not None else 0,
    )
    min_threshold = min(cfg["min_valid_pixels"]["ndvi"], cfg["min_valid_pixels"]["ndmi"])
    uncertainty = compute_uncertainty(weights, available, min_pix, min_threshold)

    return {
        "ivp": ivp,
        "s_ndvi_level": s_level,
        "s_ndvi_anomaly": s_anom,
        "s_ndmi": s_ndmi,
        "uncertainty": uncertainty,
    }


# ── Core computation ──────────────────────────────────────────────────────────


def compute(
    period: str,
    huertos: gpd.GeoDataFrame,
    ind_config: dict,
) -> tuple[list[IndicatorRecord], pd.DataFrame]:
    """
    Compute IVP for all huertos in *period*.

    Parameters
    ----------
    period : str
        YYYY-MM.
    huertos : gpd.GeoDataFrame
        Huerto polygons with a ``huerto_id`` column.
    ind_config : dict
        Loaded ``config/indicators.yaml`` (full file).

    Returns
    -------
    tuple[list[IndicatorRecord], pd.DataFrame]
        Validated IndicatorRecord objects and a flat DataFrame with all columns
        (suitable for merging with geometry and writing to GeoPackage).
    """
    cfg = ind_config["vitality"]
    weights = cfg["weights"]
    validate_weights(weights)

    # ── Load spectral inputs ──────────────────────────────────────────────────
    ndvi_stats = _load_spectral("ndvi", period, huertos)
    ndmi_stats = _load_spectral("ndmi", period, huertos)

    if ndvi_stats is None and ndmi_stats is None:
        logger.warning("[%s] No spectral inputs available for IVP. Skipping.", period)
        return [], pd.DataFrame()

    # ── Load NDVI anomaly from time-series ────────────────────────────────────
    ndvi_ts = load_timeseries(_NDVI_TS_PATH)
    ndvi_anom = _load_ndvi_anomaly(
        period,
        ndvi_ts,
        window=cfg.get("ndvi_anomaly_window", 36),
        min_periods=cfg.get("ndvi_anomaly_min_periods", 12),
    )

    # ── Score each huerto ─────────────────────────────────────────────────────
    records: list[IndicatorRecord] = []
    rows: list[dict] = []

    all_unit_ids = huertos[_UNIT_ID_COL].astype(str).tolist()

    for uid in all_unit_ids:
        ndvi_row = ndvi_stats.loc[uid] if ndvi_stats is not None and uid in ndvi_stats.index else None
        ndmi_row = ndmi_stats.loc[uid] if ndmi_stats is not None and uid in ndmi_stats.index else None

        ndvi_val  = float(ndvi_row["mean"])  if ndvi_row is not None and ndvi_row["mean"]  is not None else None
        ndmi_val  = float(ndmi_row["mean"])  if ndmi_row is not None and ndmi_row["mean"]  is not None else None
        anom_val  = float(ndvi_anom[uid])    if uid in ndvi_anom.index and np.isfinite(ndvi_anom[uid]) else None
        n_ndvi    = int(ndvi_row["n_valid_pixels"]) if ndvi_row is not None else 0
        n_ndmi    = int(ndmi_row["n_valid_pixels"]) if ndmi_row is not None else 0

        result = _score_row(
            ndvi_val, anom_val, ndmi_val,
            n_ndvi=n_ndvi,
            n_ndmi=n_ndmi,
            weights=weights,
            cfg=cfg,
        )

        ivp = result["ivp"]
        n_valid_min = min(n_ndvi, n_ndmi) if n_ndvi and n_ndmi else max(n_ndvi, n_ndmi)

        try:
            rec = IndicatorRecord(
                unit_id=uid,
                unit_type=UnitType.huerto,
                indicator_code=_INDICATOR,
                period=period,
                value=float(ivp) if ivp is not None else float("nan"),
                value_normalized=float(ivp) if ivp is not None else None,
                n_valid_pixels=n_valid_min,
                cloud_fraction=0.0,
                uncertainty=result["uncertainty"],
                source=DataSource.derived,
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
                "ivp": ivp,
                "value": float(ivp) if ivp is not None else float("nan"),
                "value_normalized": float(ivp) if ivp is not None else None,
                "s_ndvi_level": result["s_ndvi_level"],
                "s_ndvi_anomaly": result["s_ndvi_anomaly"],
                "s_ndmi": result["s_ndmi"],
                "ndvi_raw": ndvi_val,
                "ndvi_anomaly_raw": anom_val,
                "ndmi_raw": ndmi_val,
                "n_valid_pixels": n_valid_min,
                "uncertainty": result["uncertainty"],
                "is_reliable": n_valid_min >= cfg["min_valid_pixels"]["ndvi"]
                               and result["uncertainty"] <= 0.7
                               and ivp is not None,
                "weights_applied": str({k: round(v, 3) for k, v in weights.items()}),
                "computed_at": datetime.now(timezone.utc).isoformat(),
            }
        )

    n_reliable = sum(1 for r in rows if r.get("is_reliable"))
    logger.info("[%s] IVP — %d/%d huertos reliable", period, n_reliable, len(rows))
    return records, pd.DataFrame(rows)


# ── Output writers ────────────────────────────────────────────────────────────


def write_outputs(
    result_df: pd.DataFrame,
    huertos: gpd.GeoDataFrame,
    period: str,
) -> dict[str, Path]:
    """
    Write GeoPackage (EPSG:4326) and Parquet to ``data/outputs/indicators/``.

    Parameters
    ----------
    result_df : pd.DataFrame
        Output of ``compute()``.
    huertos : gpd.GeoDataFrame
        Huerto polygons (used for the geometry join).
    period : str
        YYYY-MM.

    Returns
    -------
    dict[str, Path]
        ``{'gpkg': Path, 'parquet': Path}``
    """
    _OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)

    # Spatial join → GeoPackage in web CRS
    out_gdf = huertos[[_UNIT_ID_COL, "geometry"]].merge(
        result_df, left_on=_UNIT_ID_COL, right_on="unit_id", how="left"
    )
    if out_gdf.crs is None or out_gdf.crs.to_string() != _OUTPUT_CRS:
        out_gdf = out_gdf.to_crs(_OUTPUT_CRS)

    gpkg_path = _OUTPUTS_DIR / f"IVP_{period}_huertos.gpkg"
    out_gdf.to_file(gpkg_path, driver="GPKG", layer=f"IVP_{period}")
    logger.info("[%s] IVP GeoPackage written: %s", period, gpkg_path.name)

    # Tabular Parquet (no geometry)
    parquet_path = _OUTPUTS_DIR / f"IVP_{period}_huertos.parquet"
    result_df.to_parquet(parquet_path, index=False, engine="pyarrow", compression="snappy")
    logger.info("[%s] IVP Parquet written: %s", period, parquet_path.name)

    return {"gpkg": gpkg_path, "parquet": parquet_path}


# ── Batch runner ──────────────────────────────────────────────────────────────


def run(
    period: str,
    config: dict,
    ind_config: dict | None = None,
) -> dict[str, Path]:
    """
    Load inputs, compute IVP, write outputs for one month.

    Parameters
    ----------
    period : str
        YYYY-MM.
    config : dict
        Main config.yaml (for paths / CRS).
    ind_config : dict | None
        Loaded indicators.yaml; loaded from default path if None.
    """
    if ind_config is None:
        ind_config = load_indicators_config()

    huertos = _load_huertos()
    if huertos.empty:
        logger.warning("[%s] No huerto layer — IVP skipped.", period)
        return {}

    _, result_df = compute(period, huertos, ind_config)
    if result_df.empty:
        return {}

    return write_outputs(result_df, huertos, period)


# ── CLI ───────────────────────────────────────────────────────────────────────


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m palmeral.indicators.vitality",
        description="Compute IVP (Índice de Vitalidad del Palmeral) per huerto.",
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--period", metavar="YYYY-MM")
    group.add_argument("--start",  metavar="YYYY-MM")
    parser.add_argument("--end",    metavar="YYYY-MM", default=None)
    parser.add_argument("--config",
        type=Path, default=_ROOT / "config" / "config.yaml", metavar="PATH")
    parser.add_argument("--indicators-config",
        type=Path, default=None, metavar="PATH",
        help="Override config/indicators.yaml.")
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
        [args.period]
        if args.period
        else [str(p) for p in pd.period_range(args.start, args.end or args.start, freq="M")]
    )
    for period in periods:
        try:
            run(period, config, ind_config)
        except Exception:
            logger.exception("IVP failed for %s", period)
            if len(periods) == 1:
                sys.exit(1)


if __name__ == "__main__":
    main()
