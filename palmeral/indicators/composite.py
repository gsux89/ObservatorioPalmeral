"""
palmeral.indicators.composite
==============================
Compute IEP — Índice de Estado del Palmeral — for every huerto in a month.

IEP is the top-level grove-status indicator.  It combines the three sector
indicators into a single score that reflects the overall health state of each
huerto:

  * IVP (vitality)      — higher = healthier          → contributes directly
  * IEH (water stress)  — higher = more stressed       → inverted: 1 − IEH
  * IET (thermal stress) — higher = more stressed      → inverted: 1 − IET

Formula
-------
::

    IEP = w_ivp · IVP + w_ieh · (1 − IEH) + w_iet · (1 − IET)

Range: [0, 1].  Higher = better grove state.

When one or more component indicators are unavailable for a huerto, their
weights are redistributed proportionally among the available components
(same mechanism used by the component indicators for missing spectral inputs).
The uncertainty score reflects the missing weight.

Status classes (thresholds from config/indicators.yaml)
--------------------------------------------------------
  good      IEP ≥ 0.70   — thriving; no intervention needed
  watch     IEP ≥ 0.50   — within normal range; continue monitoring
  concern   IEP ≥ 0.30   — degraded; schedule inspection within the month
  critical  IEP  < 0.30  — failing; field response required

Uncertainty propagation
-----------------------
::

    max_u         = max(u_IVP, u_IEH, u_IET)           # worst-case component
    missing_pen   = Σ(w_k for missing k) × 0.80
    uncertainty   = clip(max_u + missing_pen, 0, 1)

Taking the *maximum* rather than the mean preserves real data-quality signals.
Averaging would mask a cloud-heavy IVP (high uncertainty) when mixed with a
clear-sky IET (low uncertainty), producing misleadingly low composite
uncertainty.

Inputs consumed
---------------
*  data/outputs/indicators/IVP_{period}_huertos.parquet
*  data/outputs/indicators/IEH_{period}_huertos.parquet
*  data/outputs/indicators/IET_{period}_huertos.parquet

Outputs written
---------------
*  data/outputs/indicators/IEP_{period}_huertos.gpkg     (EPSG:4326)
*  data/outputs/indicators/IEP_{period}_huertos.parquet  (tabular, no geometry)

CLI
---
    python -m palmeral.indicators.composite --period 2024-06
    python -m palmeral.indicators.composite --start 2024-01 --end 2024-12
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
    load_indicators_config,
    redistribute_weights,
    validate_weights,
)
from palmeral.schemas import DataSource, IndicatorCode, IndicatorRecord, UnitType

logger = logging.getLogger(__name__)

_ROOT = Path(__file__).resolve().parents[2]
_IND_DIR = _ROOT / "data" / "outputs" / "indicators"
_HUERTOS_PATH = _ROOT / "data" / "raw" / "ancillary" / "huertos_palmeral.gpkg"
_OUTPUT_CRS = "EPSG:4326"
_UNIT_ID_COL = "huerto_id"

# Mirrors _formula._MISSING_WEIGHT_FACTOR — kept local to avoid importing a private name.
_MISSING_FACTOR: float = 0.80

# Status class ordering (best → worst), used for sorting in output tables.
_STATUS_ORDER = {"good": 0, "watch": 1, "concern": 2, "critical": 3, "unknown": 4}


# ── Data loaders ──────────────────────────────────────────────────────────────


def _load_huertos() -> gpd.GeoDataFrame:
    if not _HUERTOS_PATH.exists():
        logger.warning("Huerto layer not found at %s — IEP cannot be computed.", _HUERTOS_PATH)
        return gpd.GeoDataFrame()
    gdf = gpd.read_file(_HUERTOS_PATH)
    if _UNIT_ID_COL not in gdf.columns:
        gdf[_UNIT_ID_COL] = [f"HRT-{i + 1:04d}" for i in range(len(gdf))]
        logger.warning("Column '%s' missing; generated fallback IDs.", _UNIT_ID_COL)
    return gdf


def _load_indicator(code: str, period: str) -> pd.DataFrame | None:
    """
    Load a per-huerto indicator Parquet for *code* / *period*.

    Returns a DataFrame indexed by unit_id (columns: value, uncertainty,
    n_valid_pixels, is_reliable, …), or None if the file does not exist.
    """
    path = _IND_DIR / f"{code}_{period}_huertos.parquet"
    if not path.exists():
        logger.info("Component indicator not found: %s (skipped)", path.name)
        return None
    df = pd.read_parquet(path)
    if df.empty:
        return None
    if "unit_id" not in df.columns:
        logger.warning("%s has no unit_id column — cannot merge.", path.name)
        return None
    return df.set_index("unit_id")


def _get(row: pd.Series | None, col: str) -> float | None:
    """
    Safely read a float from a pandas Series row.

    Returns None when *row* is None, the column is absent, or the value is NaN.
    """
    if row is None:
        return None
    val = row.get(col)
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return None if np.isnan(f) else f


# ── Status classification ─────────────────────────────────────────────────────


def _classify_status(iep: float | None, thresholds: dict) -> str:
    """
    Map an IEP score to a status label using the thresholds from config.

    Returns 'unknown' when *iep* is None or non-finite.
    """
    if iep is None or not np.isfinite(iep):
        return "unknown"
    if iep >= thresholds["good"]:
        return "good"
    if iep >= thresholds["watch"]:
        return "watch"
    if iep >= thresholds["concern"]:
        return "concern"
    return "critical"


# ── Scoring ───────────────────────────────────────────────────────────────────


def _score_row(
    ivp: float | None,
    ieh: float | None,
    iet: float | None,
    u_ivp: float | None,
    u_ieh: float | None,
    u_iet: float | None,
    *,
    weights: dict[str, float],
) -> dict[str, Any]:
    """
    Compute IEP for one huerto from three component scores.

    IEH and IET are stress indicators; they are inverted (1 − value) before
    combination so all three components point in the same health direction.

    Uncertainty = max(component uncertainties) + missing-weight × 0.80.

    Returns a dict with keys: iep, uncertainty.
    """
    available = {
        "ivp": ivp is not None,
        "ieh": ieh is not None,
        "iet": iet is not None,
    }
    adj_w = redistribute_weights(weights, available)

    if not adj_w:
        return {"iep": None, "uncertainty": 1.0}

    # Invert stress scores: IEH and IET are "higher = worse", convert to health direction.
    health_scores: dict[str, float] = {}
    if available["ivp"]:
        health_scores["ivp"] = float(ivp)  # type: ignore[arg-type]
    if available["ieh"]:
        health_scores["ieh"] = 1.0 - float(ieh)  # type: ignore[arg-type]
    if available["iet"]:
        health_scores["iet"] = 1.0 - float(iet)  # type: ignore[arg-type]

    iep = clip_01(sum(adj_w[k] * v for k, v in health_scores.items()))

    # Uncertainty: max of known component uncertainties to preserve worst-case signal.
    known_u = [u for u in (u_ivp, u_ieh, u_iet) if u is not None]
    max_u = max(known_u) if known_u else 0.0

    # Additional penalty for any component whose Parquet was entirely missing.
    missing_w = sum(v for k, v in weights.items() if not available[k])
    uncertainty = clip_01(max_u + missing_w * _MISSING_FACTOR)

    return {"iep": iep, "uncertainty": uncertainty}


# ── Core computation ──────────────────────────────────────────────────────────


def compute(
    period: str,
    huertos: gpd.GeoDataFrame,
    ind_config: dict,
) -> tuple[list[IndicatorRecord], pd.DataFrame]:
    """
    Compute IEP for all huertos in *period*.

    Reads pre-computed IVP, IEH, IET Parquet files from data/outputs/indicators/.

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
        Validated IndicatorRecord objects and a flat DataFrame with all columns.
    """
    cfg = ind_config["composite"]
    weights = cfg["weights"]
    validate_weights(weights)
    status_thr = cfg["status_thresholds"]

    # Load component indicator results for this period.
    ivp_df = _load_indicator("IVP", period)
    ieh_df = _load_indicator("IEH", period)
    iet_df = _load_indicator("IET", period)

    if ivp_df is None and ieh_df is None and iet_df is None:
        logger.warning("[%s] No component indicators available for IEP. Skipping.", period)
        return [], pd.DataFrame()

    n_available = sum(x is not None for x in (ivp_df, ieh_df, iet_df))
    logger.info("[%s] IEP — %d/3 component indicators available.", period, n_available)

    records: list[IndicatorRecord] = []
    rows: list[dict] = []

    for uid in huertos[_UNIT_ID_COL].astype(str).tolist():
        ivp_row = ivp_df.loc[uid] if ivp_df is not None and uid in ivp_df.index else None
        ieh_row = ieh_df.loc[uid] if ieh_df is not None and uid in ieh_df.index else None
        iet_row = iet_df.loc[uid] if iet_df is not None and uid in iet_df.index else None

        ivp = _get(ivp_row, "value")
        ieh = _get(ieh_row, "value")
        iet = _get(iet_row, "value")
        u_ivp = _get(ivp_row, "uncertainty")
        u_ieh = _get(ieh_row, "uncertainty")
        u_iet = _get(iet_row, "uncertainty")

        result = _score_row(ivp, ieh, iet, u_ivp, u_ieh, u_iet, weights=weights)
        iep = result["iep"]
        uncert = result["uncertainty"]
        status = _classify_status(iep, status_thr)

        # n_valid_pixels: minimum across available components (most conservative estimate).
        pix_counts = []
        for row in (ivp_row, ieh_row, iet_row):
            v = _get(row, "n_valid_pixels")
            if v is not None:
                pix_counts.append(int(v))
        n_pix = min(pix_counts) if pix_counts else 0

        is_reliable = iep is not None and uncert <= 0.40

        try:
            rec = IndicatorRecord(
                unit_id=uid,
                unit_type=UnitType.huerto,
                indicator_code=IndicatorCode.IEP,
                period=period,
                value=float(iep) if iep is not None else float("nan"),
                value_normalized=float(iep) if iep is not None else None,
                n_valid_pixels=n_pix,
                cloud_fraction=0.0,
                uncertainty=uncert,
                source=DataSource.derived,
                computed_at=datetime.now(timezone.utc),
            )
            records.append(rec)
        except Exception as exc:
            logger.warning("IndicatorRecord validation failed for %s: %s", uid, exc)

        rows.append(
            {
                "unit_id": uid,
                "period": period,
                "indicator_code": "IEP",
                "iep": iep,
                "value": float(iep) if iep is not None else float("nan"),
                "value_normalized": float(iep) if iep is not None else None,
                "status": status,
                # Component scores (original, not inverted — for auditability)
                "ivp": ivp,
                "ieh": ieh,
                "iet": iet,
                # Component contributions (inverted stress scores)
                "c_ivp": float(ivp) if ivp is not None else None,
                "c_ieh": (1.0 - float(ieh)) if ieh is not None else None,
                "c_iet": (1.0 - float(iet)) if iet is not None else None,
                # Component uncertainties
                "u_ivp": u_ivp,
                "u_ieh": u_ieh,
                "u_iet": u_iet,
                "uncertainty": uncert,
                "is_reliable": is_reliable,
                "n_valid_pixels": n_pix,
                "weights_applied": str({k: round(v, 3) for k, v in weights.items()}),
                "computed_at": datetime.now(timezone.utc).isoformat(),
            }
        )

    result_df = pd.DataFrame(rows)
    if not result_df.empty:
        n_reliable = result_df["is_reliable"].sum()
        status_counts = result_df["status"].value_counts().to_dict()
        logger.info(
            "[%s] IEP — %d/%d reliable; status breakdown: %s",
            period, n_reliable, len(rows), status_counts,
        )

    return records, result_df


# ── Output writers ────────────────────────────────────────────────────────────


def write_outputs(
    result_df: pd.DataFrame,
    huertos: gpd.GeoDataFrame,
    period: str,
) -> dict[str, Path]:
    """
    Write GeoPackage (EPSG:4326) and Parquet to ``data/outputs/indicators/``.

    Returns
    -------
    dict[str, Path]
        ``{'gpkg': Path, 'parquet': Path}``
    """
    _IND_DIR.mkdir(parents=True, exist_ok=True)

    out_gdf = huertos[[_UNIT_ID_COL, "geometry"]].merge(
        result_df, left_on=_UNIT_ID_COL, right_on="unit_id", how="left"
    )
    if out_gdf.crs is None or out_gdf.crs.to_string() != _OUTPUT_CRS:
        out_gdf = out_gdf.to_crs(_OUTPUT_CRS)

    # Sort by status severity so most critical huertos appear first in the layer.
    out_gdf["_status_order"] = out_gdf["status"].map(_STATUS_ORDER).fillna(4)
    out_gdf = out_gdf.sort_values("_status_order").drop(columns="_status_order")

    gpkg_path = _IND_DIR / f"IEP_{period}_huertos.gpkg"
    out_gdf.to_file(gpkg_path, driver="GPKG", layer=f"IEP_{period}")
    logger.info("[%s] IEP GeoPackage written: %s", period, gpkg_path.name)

    parquet_path = _IND_DIR / f"IEP_{period}_huertos.parquet"
    result_df.to_parquet(parquet_path, index=False, engine="pyarrow", compression="snappy")
    logger.info("[%s] IEP Parquet written: %s", period, parquet_path.name)

    return {"gpkg": gpkg_path, "parquet": parquet_path}


# ── Batch runner ──────────────────────────────────────────────────────────────


def run(
    period: str,
    config: dict,
    ind_config: dict | None = None,
) -> dict[str, Path]:
    """
    Load huertos, compute IEP, write outputs for one month.

    IVP, IEH, and IET Parquet files must already exist for *period* in
    ``data/outputs/indicators/``.  Run the individual indicator modules first.

    Parameters
    ----------
    period : str
        YYYY-MM.
    config : dict
        Main config.yaml (passed for consistency with other run() signatures).
    ind_config : dict | None
        Loaded indicators.yaml; loaded from default path if None.
    """
    if ind_config is None:
        ind_config = load_indicators_config()

    huertos = _load_huertos()
    if huertos.empty:
        logger.warning("[%s] No huerto layer — IEP skipped.", period)
        return {}

    _, result_df = compute(period, huertos, ind_config)
    if result_df.empty:
        return {}

    return write_outputs(result_df, huertos, period)


# ── CLI ───────────────────────────────────────────────────────────────────────


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m palmeral.indicators.composite",
        description=(
            "Compute IEP (Índice de Estado del Palmeral) per huerto. "
            "Requires IVP, IEH, and IET to have been computed first."
        ),
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--period", metavar="YYYY-MM", help="Single month to process.")
    group.add_argument("--start",  metavar="YYYY-MM", help="Start of date range.")
    parser.add_argument("--end",   metavar="YYYY-MM", default=None,
        help="End of date range (inclusive). Defaults to --start.")
    parser.add_argument("--config",
        type=Path, default=_ROOT / "config" / "config.yaml", metavar="PATH",
        help="Path to config.yaml.")
    parser.add_argument("--indicators-config",
        type=Path, default=None, metavar="PATH",
        help="Override config/indicators.yaml.")
    parser.add_argument("--verbose", "-v", action="store_true",
        help="Enable DEBUG logging.")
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
    ind_config = load_indicators_config(
        str(args.indicators_config) if args.indicators_config else None
    )

    periods = (
        [args.period]
        if args.period
        else [str(p) for p in pd.period_range(args.start, args.end or args.start, freq="M")]
    )
    for period in periods:
        try:
            paths = run(period, config, ind_config)
            if paths:
                logger.info("[%s] IEP complete: %s", period, ", ".join(p.name for p in paths.values()))
        except Exception:
            logger.exception("IEP failed for %s", period)
            if len(periods) == 1:
                sys.exit(1)


if __name__ == "__main__":
    main()
