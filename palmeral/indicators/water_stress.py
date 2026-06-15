"""
palmeral.indicators.water_stress
=================================
Compute IEH — Índice de Estrés Hídrico — for every huerto in a month.

IEH measures canopy water stress by combining four signals:

  1. NDMI              — leaf water content (SWIR, B08−B11): low NDMI → dry leaves
  2. NDRE              — red-edge chlorophyll proxy: stress suppresses chlorophyll
  3. Precipitation anomaly — regional rainfall deficit amplifies canopy stress
  4. Soil-moisture anomaly — sub-surface dryness context from ERA5-Land

Range: [0, 1].  Higher = more water stress.

Formula
-------
Each spectral component is inverted (high raw value → low stress → low score)::

    ndmi_stress   = 1 − clip((NDMI − ndmi_min) / (ndmi_max − ndmi_min), 0, 1)
    ndre_stress   = 1 − clip((NDRE − ndre_min) / (ndre_max − ndre_min), 0, 1)

Climate components treat a deficit (negative anomaly) as stress; positive
anomalies contribute 0 (no additional stress)::

    precip_stress = clip(−Δ_precip / precip_scale, 0, 1)
    sm_stress     = clip(−Δ_sm     / sm_scale,     0, 1)

    IEH = w_ndmi · ndmi_stress + w_ndre · ndre_stress
        + w_precip · precip_stress + w_sm · sm_stress

Spatial note: precipitation and soil-moisture anomalies are AOI-wide scalars
(single ERA5-Land pixel).  They shift all huertos uniformly; inter-huerto
variation is captured entirely by the spectral components (NDMI, NDRE).

When climate inputs are unavailable, their combined weight is redistributed
among the spectral inputs if ``redistribute_missing_climate: true`` is set
in config/indicators.yaml.

Inputs consumed
---------------
*  NDMI composite COG   → data/processed/ndmi/ndmi_s2_monthly_{period}_composite.tif
*  NDRE composite COG   → data/processed/ndre/ndre_s2_monthly_{period}_composite.tif
*  Precip time-series   → data/processed/timeseries/timeseries_precip_*_monthly_aoi.parquet
*  SM time-series       → data/processed/timeseries/timeseries_sm_*_monthly_aoi.parquet

Outputs written
---------------
*  data/outputs/indicators/IEH_{period}_huertos.gpkg
*  data/outputs/indicators/IEH_{period}_huertos.parquet

CLI
---
    python -m palmeral.indicators.water_stress --period 2024-06
    python -m palmeral.indicators.water_stress --start 2024-01 --end 2024-12 \\
        --precip-source chirps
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
    normalize_linear,
    redistribute_weights,
    validate_weights,
)
from palmeral.indicators.zonal import zonal_stats_from_cog
from palmeral.schemas import DataSource, IndicatorCode, IndicatorRecord, UnitType

logger = logging.getLogger(__name__)

_ROOT = Path(__file__).resolve().parents[2]
_INDICATOR = IndicatorCode.IEH
_HUERTOS_PATH = _ROOT / "data" / "raw" / "ancillary" / "huertos_palmeral.gpkg"
_OUTPUTS_DIR = _ROOT / "data" / "outputs" / "indicators"
_OUTPUT_CRS = "EPSG:4326"
_UNIT_ID_COL = "huerto_id"

# Climate time-series live under timeseries/ with a fixed schema.
# Source name in the filename is configurable via CLI; default is era5land.
_TIMESERIES_DIR = _ROOT / "data" / "processed" / "timeseries"


# ── Data loaders ──────────────────────────────────────────────────────────────


def _load_huertos() -> gpd.GeoDataFrame:
    if not _HUERTOS_PATH.exists():
        logger.warning("Huerto layer not found at %s — IEH cannot be computed.", _HUERTOS_PATH)
        return gpd.GeoDataFrame()
    gdf = gpd.read_file(_HUERTOS_PATH)
    if _UNIT_ID_COL not in gdf.columns:
        gdf[_UNIT_ID_COL] = [f"HRT-{i + 1:04d}" for i in range(len(gdf))]
    return gdf


def _load_spectral(variable: str, period: str, huertos: gpd.GeoDataFrame) -> pd.DataFrame | None:
    """Load per-huerto zonal stats from the composite COG. Returns None if missing."""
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


def _load_climate_anomaly(variable: str, period: str, source: str) -> float | None:
    """
    Look up the AOI-mean anomaly for *variable* / *period* / *source* from the
    climate Parquet time-series.

    Returns the scalar anomaly (mm or m³/m³), or None if unavailable.
    """
    ts_path = _TIMESERIES_DIR / f"timeseries_{variable}_{source}_monthly_aoi.parquet"
    if not ts_path.exists():
        logger.debug("Climate TS not found: %s", ts_path.name)
        return None

    ts = pd.read_parquet(ts_path)
    row = ts[(ts["period"] == period) & (ts["variable"] == variable) & (ts["source"] == source)]
    if row.empty or row.iloc[0]["aoi_anomaly"] is None:
        return None

    anom = row.iloc[0]["aoi_anomaly"]
    return None if (anom is None or (isinstance(anom, float) and np.isnan(anom))) else float(anom)


# ── Scoring ───────────────────────────────────────────────────────────────────


def _score_row(
    ndmi: float | None,
    ndre: float | None,
    precip_anom: float | None,
    sm_anom: float | None,
    *,
    n_ndmi: int,
    n_ndre: int,
    weights: dict[str, float],
    cfg: dict,
) -> dict[str, Any]:
    """
    Compute IEH scores for one huerto row.

    Spectral components are inverted (high NDMI/NDRE → healthy → low stress).
    Climate components: negative anomaly (deficit) → stress; positive → 0.
    """
    thr = cfg["thresholds"]

    # 1. NDMI stress: inverted NDMI level (dry leaves = stress)
    s_ndmi = (
        normalize_linear(ndmi, thr["ndmi_min"], thr["ndmi_max"], invert=True)
        if ndmi is not None and np.isfinite(ndmi)
        else None
    )

    # 2. NDRE stress: inverted NDRE level (chlorophyll depletion = stress)
    s_ndre = (
        normalize_linear(ndre, thr["ndre_min"], thr["ndre_max"], invert=True)
        if ndre is not None and np.isfinite(ndre)
        else None
    )

    # 3. Precipitation stress: negative anomaly maps to [0, 1];
    #    zero or positive anomaly → 0 (no precipitation stress).
    #    clip(−Δ / scale, 0, 1)
    s_precip = (
        clip_01(-precip_anom / thr["precip_anomaly_scale"])
        if precip_anom is not None and np.isfinite(precip_anom) and thr["precip_anomaly_scale"] > 0
        else None
    )

    # 4. Soil-moisture stress: negative SM anomaly → drier → more stress.
    s_sm = (
        clip_01(-sm_anom / thr["sm_anomaly_scale"])
        if sm_anom is not None and np.isfinite(sm_anom) and thr["sm_anomaly_scale"] > 0
        else None
    )

    available = {
        "ndmi":          s_ndmi   is not None,
        "ndre":          s_ndre   is not None,
        "precip_anomaly": s_precip is not None,
        "sm_anomaly":    s_sm     is not None,
    }

    # Optional: redistribute climate weight to spectral when missing
    redistribute = cfg.get("redistribute_missing_climate", True)
    if not redistribute:
        adj_w = redistribute_weights(weights, available)
    else:
        # Always redistribute all missing weight (including climate)
        adj_w = redistribute_weights(weights, available)

    if not adj_w:
        return {
            "ieh": None,
            "s_ndmi": None,
            "s_ndre": None,
            "s_precip": None,
            "s_sm": None,
            "uncertainty": 1.0,
        }

    scores = {"ndmi": s_ndmi, "ndre": s_ndre, "precip_anomaly": s_precip, "sm_anomaly": s_sm}
    ieh = clip_01(sum(adj_w[k] * v for k, v in scores.items() if v is not None))

    min_pix = min(n_ndmi if s_ndmi is not None else 0, n_ndre if s_ndre is not None else 0) \
              or max(n_ndmi, n_ndre)
    min_threshold = min(cfg["min_valid_pixels"]["ndmi"], cfg["min_valid_pixels"]["ndre"])
    uncertainty = compute_uncertainty(weights, available, min_pix, min_threshold)

    return {
        "ieh": ieh,
        "s_ndmi": s_ndmi,
        "s_ndre": s_ndre,
        "s_precip": s_precip,
        "s_sm": s_sm,
        "uncertainty": uncertainty,
    }


# ── Core computation ──────────────────────────────────────────────────────────


def compute(
    period: str,
    huertos: gpd.GeoDataFrame,
    ind_config: dict,
    *,
    precip_source: str = "era5land",
    sm_source: str = "era5land",
) -> tuple[list[IndicatorRecord], pd.DataFrame]:
    """
    Compute IEH for all huertos in *period*.

    Parameters
    ----------
    period : str
        YYYY-MM.
    huertos : gpd.GeoDataFrame
        Huerto polygons.
    ind_config : dict
        Loaded ``config/indicators.yaml``.
    precip_source : str
        Source name for the precipitation time-series (e.g. 'era5land', 'chirps').
    sm_source : str
        Source name for the soil-moisture time-series (e.g. 'era5land').
    """
    cfg = ind_config["water_stress"]
    weights = cfg["weights"]
    validate_weights(weights)

    # ── Spectral inputs (per-huerto) ──────────────────────────────────────────
    ndmi_stats = _load_spectral("ndmi", period, huertos)
    ndre_stats = _load_spectral("ndre", period, huertos)

    if ndmi_stats is None and ndre_stats is None:
        logger.warning("[%s] No spectral inputs for IEH. Skipping.", period)
        return [], pd.DataFrame()

    # ── Climate inputs (AOI scalars) ──────────────────────────────────────────
    precip_anom = _load_climate_anomaly("precip", period, precip_source)
    sm_anom     = _load_climate_anomaly("sm",     period, sm_source)

    if precip_anom is None:
        logger.info("[%s] Precipitation anomaly unavailable (%s).", period, precip_source)
    if sm_anom is None:
        logger.info("[%s] Soil-moisture anomaly unavailable (%s).", period, sm_source)

    # ── Score each huerto ─────────────────────────────────────────────────────
    records: list[IndicatorRecord] = []
    rows: list[dict] = []

    for uid in huertos[_UNIT_ID_COL].astype(str).tolist():
        ndmi_row = ndmi_stats.loc[uid] if ndmi_stats is not None and uid in ndmi_stats.index else None
        ndre_row = ndre_stats.loc[uid] if ndre_stats is not None and uid in ndre_stats.index else None

        ndmi_val = float(ndmi_row["mean"]) if ndmi_row is not None and ndmi_row["mean"] is not None else None
        ndre_val = float(ndre_row["mean"]) if ndre_row is not None and ndre_row["mean"] is not None else None
        n_ndmi   = int(ndmi_row["n_valid_pixels"]) if ndmi_row is not None else 0
        n_ndre   = int(ndre_row["n_valid_pixels"]) if ndre_row is not None else 0

        result = _score_row(
            ndmi_val, ndre_val, precip_anom, sm_anom,
            n_ndmi=n_ndmi, n_ndre=n_ndre,
            weights=weights, cfg=cfg,
        )

        ieh = result["ieh"]
        n_valid_min = min(n_ndmi, n_ndre) if n_ndmi and n_ndre else max(n_ndmi, n_ndre)

        try:
            rec = IndicatorRecord(
                unit_id=uid,
                unit_type=UnitType.huerto,
                indicator_code=_INDICATOR,
                period=period,
                value=float(ieh) if ieh is not None else float("nan"),
                value_normalized=float(ieh) if ieh is not None else None,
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
                "ieh": ieh,
                "value": float(ieh) if ieh is not None else float("nan"),
                "value_normalized": float(ieh) if ieh is not None else None,
                "s_ndmi": result["s_ndmi"],
                "s_ndre": result["s_ndre"],
                "s_precip": result["s_precip"],
                "s_sm": result["s_sm"],
                "ndmi_raw": ndmi_val,
                "ndre_raw": ndre_val,
                "precip_anomaly_aoi": precip_anom,
                "sm_anomaly_aoi": sm_anom,
                "precip_source": precip_source,
                "sm_source": sm_source,
                "n_valid_pixels": n_valid_min,
                "uncertainty": result["uncertainty"],
                "is_reliable": n_valid_min >= cfg["min_valid_pixels"]["ndmi"]
                               and result["uncertainty"] <= 0.7
                               and ieh is not None,
                "weights_applied": str({k: round(v, 3) for k, v in weights.items()}),
                "computed_at": datetime.now(timezone.utc).isoformat(),
            }
        )

    n_reliable = sum(1 for r in rows if r.get("is_reliable"))
    logger.info("[%s] IEH — %d/%d huertos reliable", period, n_reliable, len(rows))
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

    gpkg_path = _OUTPUTS_DIR / f"IEH_{period}_huertos.gpkg"
    out_gdf.to_file(gpkg_path, driver="GPKG", layer=f"IEH_{period}")
    logger.info("[%s] IEH GeoPackage written: %s", period, gpkg_path.name)

    parquet_path = _OUTPUTS_DIR / f"IEH_{period}_huertos.parquet"
    result_df.to_parquet(parquet_path, index=False, engine="pyarrow", compression="snappy")
    logger.info("[%s] IEH Parquet written: %s", period, parquet_path.name)

    return {"gpkg": gpkg_path, "parquet": parquet_path}


# ── Batch runner ──────────────────────────────────────────────────────────────


def run(
    period: str,
    config: dict,
    ind_config: dict | None = None,
    *,
    precip_source: str = "era5land",
    sm_source: str = "era5land",
) -> dict[str, Path]:
    if ind_config is None:
        ind_config = load_indicators_config()
    huertos = _load_huertos()
    if huertos.empty:
        return {}
    _, result_df = compute(period, huertos, ind_config,
                           precip_source=precip_source, sm_source=sm_source)
    if result_df.empty:
        return {}
    return write_outputs(result_df, huertos, period)


# ── CLI ───────────────────────────────────────────────────────────────────────


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m palmeral.indicators.water_stress",
        description="Compute IEH (Índice de Estrés Hídrico) per huerto.",
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--period", metavar="YYYY-MM")
    group.add_argument("--start",  metavar="YYYY-MM")
    parser.add_argument("--end",    metavar="YYYY-MM", default=None)
    parser.add_argument("--precip-source", dest="precip_source",
        choices=["era5land", "chirps", "aemet"], default="era5land",
        help="Climate source for precipitation anomaly (default: era5land).")
    parser.add_argument("--sm-source", dest="sm_source",
        choices=["era5land", "smap", "smos"], default="era5land",
        help="Climate source for soil-moisture anomaly (default: era5land).")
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
            run(period, config, ind_config,
                precip_source=args.precip_source, sm_source=args.sm_source)
        except Exception:
            logger.exception("IEH failed for %s", period)
            if len(periods) == 1:
                sys.exit(1)


if __name__ == "__main__":
    main()
