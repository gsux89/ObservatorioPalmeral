"""
palmeral.indicators.alerts
==========================
Rank and export field-inspection alerts for the Palmeral de Elche.

Four alert types are evaluated per huerto per month:

VEGETATION_DECLINE
  Fires when IVP has declined persistently over the last N months.  Both a
  cumulative-drop check (IVP dropped ≥ min_drop over the window) and a
  linear-regression slope check (slope < slope_threshold IVP/month) are
  applied; either is sufficient to trigger.

THERMAL_STRESS
  Fires when the current IET ≥ iet_threshold.  Immediate, single-period check.

MOISTURE_STRESS
  Fires when the current IEH ≥ ieh_threshold.  Immediate, single-period check.

COMPOSITE_CRITICAL
  Fires when the current IEP ≤ iep_threshold, signalling overall grove health
  failure.  Acts as a catch-all for huertos that are stressed across multiple
  dimensions simultaneously.

Uncertainty guard
-----------------
Every alert carries an ``uncertainty`` field derived from the underlying
indicator.  When uncertainty ≥ ``alerts.uncertainty_threshold`` (from config),
``needs_verification`` is set to True and the ``why`` string says so
explicitly.  High-uncertainty alerts are *not suppressed* — field verification
itself is an appropriate response to data uncertainty — but they rank lower
because priority_score = severity × confidence (= 1 − uncertainty).

Ranking
-------
For each huerto, *all* alert types that fired are reported.  The output is
sorted by ``priority_score`` descending (highest priority first).  A secondary
"ranked priority zones" table groups by huerto, taking the worst alert per
unit and the maximum priority_score, to produce a concise inspection list.

Inputs consumed
---------------
*  data/outputs/indicators/IVP_{period}_huertos.parquet   — current + history
*  data/outputs/indicators/IEH_{period}_huertos.parquet
*  data/outputs/indicators/IET_{period}_huertos.parquet
*  data/outputs/indicators/IEP_{period}_huertos.parquet

Outputs written
---------------
*  data/outputs/alerts/alerts_{period}.gpkg      (EPSG:4326, all alerts with geometry)
*  data/outputs/alerts/alerts_{period}.geojson   (web delivery)
*  data/outputs/alerts/alerts_{period}.csv       (flat, all alerts)
*  data/outputs/alerts/priority_zones_{period}.csv  (one row per huerto, ranked)

CLI
---
    python -m palmeral.indicators.alerts --period 2024-06
    python -m palmeral.indicators.alerts --start 2024-01 --end 2024-12
    python -m palmeral.indicators.alerts --period 2024-06 --min-severity 0.3
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
import yaml

from palmeral.indicators._formula import clip_01, load_indicators_config

logger = logging.getLogger(__name__)

_ROOT = Path(__file__).resolve().parents[2]
_IND_DIR = _ROOT / "data" / "outputs" / "indicators"
_HUERTOS_PATH = _ROOT / "data" / "raw" / "ancillary" / "huertos_palmeral.gpkg"
_OUTPUT_CRS = "EPSG:4326"
_UNIT_ID_COL = "huerto_id"

# Alert type constants — stable strings used in outputs and by downstream code.
ALERT_VEGETATION_DECLINE = "VEGETATION_DECLINE"
ALERT_THERMAL_STRESS     = "THERMAL_STRESS"
ALERT_MOISTURE_STRESS    = "MOISTURE_STRESS"
ALERT_COMPOSITE_CRITICAL = "COMPOSITE_CRITICAL"


# ── Alert data model ──────────────────────────────────────────────────────────


@dataclass
class Alert:
    """One alert for one huerto in one period."""

    unit_id: str
    period: str
    alert_type: str

    severity: float
    """0–1.  Higher = more urgent.  Derived from how far the value exceeds the threshold."""

    uncertainty: float
    """0–1.  Inherited from the underlying indicator's uncertainty score."""

    confidence: float
    """= 1 − uncertainty.  Multiplied by severity to produce priority_score."""

    priority_score: float
    """= severity × confidence.  Used for ranking. High uncertainty → lower rank."""

    needs_verification: bool
    """True when uncertainty ≥ uncertainty_threshold.  Alert is real but data is suspect."""

    why: str
    """Human-readable explanation of why this alert fired and what it means."""

    evidence: dict[str, Any]
    """Key values that triggered the alert (for auditability and dashboard tooltips)."""

    computed_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


# ── Data loaders ──────────────────────────────────────────────────────────────


def _load_huertos() -> gpd.GeoDataFrame:
    if not _HUERTOS_PATH.exists():
        logger.warning("Huerto layer not found at %s — alerts cannot be spatialised.", _HUERTOS_PATH)
        return gpd.GeoDataFrame()
    gdf = gpd.read_file(_HUERTOS_PATH)
    if _UNIT_ID_COL not in gdf.columns:
        gdf[_UNIT_ID_COL] = [f"HRT-{i + 1:04d}" for i in range(len(gdf))]
    return gdf


def _load_indicator(code: str, period: str) -> pd.DataFrame | None:
    """Load a single-period indicator Parquet. Returns None if missing."""
    path = _IND_DIR / f"{code}_{period}_huertos.parquet"
    if not path.exists():
        logger.info("Alert input not found: %s", path.name)
        return None
    df = pd.read_parquet(path)
    return df if not df.empty else None


def _load_ivp_history(period: str, lookback_months: int) -> pd.DataFrame:
    """
    Load IVP Parquet files for the *lookback_months* months ending at (and
    including) *period*.

    Globbing backwards from *period* avoids the assumption that every month
    has been processed — sparse archives are handled gracefully.

    Returns a long-format DataFrame with columns: unit_id, period, value,
    uncertainty, is_reliable, n_valid_pixels.  Empty if no files exist.
    """
    year, month = map(int, period.split("-"))

    periods_needed = []
    y, m = year, month
    for _ in range(lookback_months + 1):
        periods_needed.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            m = 12
            y -= 1

    wanted_cols = ["unit_id", "period", "value", "uncertainty", "is_reliable", "n_valid_pixels"]
    dfs = []
    for p in periods_needed:
        path = _IND_DIR / f"IVP_{p}_huertos.parquet"
        if not path.exists():
            continue
        df = pd.read_parquet(path)
        # Keep only columns that exist to be robust against schema evolution.
        cols = [c for c in wanted_cols if c in df.columns]
        dfs.append(df[cols])

    if not dfs:
        return pd.DataFrame(columns=wanted_cols)

    combined = pd.concat(dfs, ignore_index=True).sort_values("period").reset_index(drop=True)
    return combined


def _get_scalar(df: pd.DataFrame | None, uid: str, col: str) -> float | None:
    """Extract a scalar value for *uid* from a per-period indicator DataFrame."""
    if df is None:
        return None
    row = df[df["unit_id"] == uid]
    if row.empty:
        return None
    v = row.iloc[0].get(col)
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if np.isnan(f) else f


# ── Alert detectors ───────────────────────────────────────────────────────────


def _detect_vegetation_decline(
    uid: str,
    ivp_history: pd.DataFrame,
    period: str,
    cfg: dict,
    uncertainty_threshold: float,
) -> Alert | None:
    """
    Return a VEGETATION_DECLINE alert if IVP has declined persistently.

    Two independent triggers are checked:
    1. Total IVP drop ≥ min_drop over the look-back window (and current < start).
    2. Linear regression slope < slope_threshold IVP/month.

    A unit with fewer than ``min_reliable_periods`` periods where is_reliable
    is True is not flagged for trend alerts — too little data to trust.

    Both triggers can fire simultaneously; the why string reports all that did.
    Severity is driven by the magnitude of the total IVP drop.
    """
    lookback    = int(cfg["lookback_months"])
    min_drop    = float(cfg["min_drop"])
    slope_thr   = float(cfg["slope_threshold"])
    max_drop    = float(cfg.get("max_drop_for_full_severity", 0.30))
    min_rel     = int(cfg.get("min_reliable_periods", 2))

    unit_ts = (
        ivp_history[ivp_history["unit_id"] == uid]
        .sort_values("period")
        .reset_index(drop=True)
    )

    if len(unit_ts) < 2:
        return None

    # Require a minimum number of reliable periods before trusting a trend signal.
    n_reliable = int(unit_ts.get("is_reliable", pd.Series(dtype=bool)).sum()) \
                 if "is_reliable" in unit_ts.columns else 0
    if n_reliable < min_rel:
        return None

    # --- linear regression ---
    def _period_months(p: str) -> int:
        y, m = map(int, p.split("-"))
        return y * 12 + m

    x = unit_ts["period"].apply(_period_months).values.astype(float)
    y_vals = unit_ts["value"].values.astype(float)

    valid_mask = ~np.isnan(y_vals)
    if valid_mask.sum() < 2:
        return None

    x_v = x[valid_mask] - x[valid_mask][0]   # centre to reduce floating-point drift
    y_v = y_vals[valid_mask]
    slope = float(np.polyfit(x_v, y_v, 1)[0])

    # --- cumulative drop ---
    first_val = float(y_v[0])
    last_val  = float(y_v[-1])
    total_drop = first_val - last_val   # positive = decline

    triggered_by_drop  = total_drop >= min_drop and last_val < first_val
    triggered_by_slope = slope < slope_thr

    if not triggered_by_drop and not triggered_by_slope:
        return None

    # Severity: driven by total IVP drop, bounded by max_drop_for_full_severity.
    severity = clip_01(max(total_drop, 0.0) / max_drop)

    # Uncertainty from the current period's IVP row, defaulting to 0.5 if absent.
    current_row = unit_ts[unit_ts["period"] == period]
    uncertainty = float(current_row["uncertainty"].iloc[0]) \
                  if not current_row.empty and "uncertainty" in current_row.columns \
                  else 0.5
    confidence = 1.0 - uncertainty
    priority_score = severity * confidence

    needs_verification = uncertainty >= uncertainty_threshold

    # Build the "why" string so field teams understand the trigger immediately.
    why_parts = []
    if triggered_by_drop:
        why_parts.append(
            f"IVP dropped {total_drop:.2f} over {len(unit_ts)} months "
            f"(from {first_val:.2f} → {last_val:.2f}; threshold: {min_drop:.2f})"
        )
    if triggered_by_slope:
        why_parts.append(
            f"decline rate {slope:+.3f} IVP/month (threshold: {slope_thr:.3f})"
        )
    if needs_verification:
        why_parts.append(
            f"DATA QUALITY NOTE: underlying uncertainty {uncertainty:.2f} exceeds "
            f"threshold {uncertainty_threshold:.2f} — field check needed to confirm"
        )
    why = ".  ".join(why_parts) + "."

    evidence = {
        "ivp_first": round(first_val, 4),
        "ivp_current": round(last_val, 4),
        "total_drop": round(total_drop, 4),
        "slope_per_month": round(slope, 5),
        "n_periods_analysed": int(len(unit_ts)),
        "n_reliable_periods": n_reliable,
        "triggered_by": [
            t for t, flag in [("drop", triggered_by_drop), ("slope", triggered_by_slope)] if flag
        ],
    }

    return Alert(
        unit_id=uid,
        period=period,
        alert_type=ALERT_VEGETATION_DECLINE,
        severity=round(severity, 4),
        uncertainty=round(uncertainty, 4),
        confidence=round(confidence, 4),
        priority_score=round(priority_score, 4),
        needs_verification=needs_verification,
        why=why,
        evidence=evidence,
    )


def _detect_single_period(
    uid: str,
    period: str,
    value: float | None,
    uncertainty: float | None,
    *,
    alert_type: str,
    threshold: float,
    above: bool,
    indicator_label: str,
    max_excess_for_full_severity: float,
    uncertainty_threshold: float,
) -> Alert | None:
    """
    Generic single-period threshold alert (used for IET, IEH, and IEP).

    Parameters
    ----------
    above : bool
        True → alert fires when value > threshold (IET, IEH).
        False → alert fires when value < threshold (IEP, where low = critical).
    max_excess_for_full_severity : float
        How far beyond the threshold constitutes severity 1.0.
    """
    if value is None:
        return None

    excess = (value - threshold) if above else (threshold - value)
    if excess <= 0:
        return None

    severity = clip_01(excess / max_excess_for_full_severity)
    unc = uncertainty if uncertainty is not None else 0.5
    confidence = 1.0 - unc
    priority_score = severity * confidence
    needs_verification = unc >= uncertainty_threshold

    direction = "above" if above else "below"
    why_parts = [
        f"{indicator_label} = {value:.3f} is {direction} threshold {threshold:.2f} "
        f"(excess {excess:+.3f}; severity {severity:.2f})"
    ]
    if needs_verification:
        why_parts.append(
            f"DATA QUALITY NOTE: uncertainty {unc:.2f} ≥ {uncertainty_threshold:.2f} "
            "— verify with field observation before acting"
        )
    why = ".  ".join(why_parts) + "."

    evidence = {
        f"{indicator_label.lower()}_value": round(value, 4),
        "threshold": threshold,
        "excess": round(excess, 4),
    }

    return Alert(
        unit_id=uid,
        period=period,
        alert_type=alert_type,
        severity=round(severity, 4),
        uncertainty=round(unc, 4),
        confidence=round(confidence, 4),
        priority_score=round(priority_score, 4),
        needs_verification=needs_verification,
        why=why,
        evidence=evidence,
    )


# ── Core computation ──────────────────────────────────────────────────────────


def compute(
    period: str,
    huertos: gpd.GeoDataFrame,
    ind_config: dict,
    *,
    min_severity: float = 0.0,
) -> list[Alert]:
    """
    Evaluate all alert rules for all huertos in *period*.

    Parameters
    ----------
    period : str
        YYYY-MM — the reference month.
    huertos : gpd.GeoDataFrame
        Huerto polygons with a ``huerto_id`` column.
    ind_config : dict
        Loaded ``config/indicators.yaml``.
    min_severity : float
        Alerts with severity < this value are excluded (useful for testing).

    Returns
    -------
    list[Alert]
        All alerts that fired, sorted by priority_score descending.
    """
    acfg = ind_config["alerts"]
    unc_thr = float(acfg["uncertainty_threshold"])

    # Load current-period indicators.
    ieh_df = _load_indicator("IEH", period)
    iet_df = _load_indicator("IET", period)
    iep_df = _load_indicator("IEP", period)

    # Load IVP history for trend analysis.
    lookback = int(acfg["vegetation_decline"]["lookback_months"])
    ivp_history = _load_ivp_history(period, lookback)

    unit_ids = huertos[_UNIT_ID_COL].astype(str).tolist()
    all_alerts: list[Alert] = []

    for uid in unit_ids:
        # ── 1. Vegetation decline (multi-period trend) ────────────────────────
        if not ivp_history.empty:
            alert = _detect_vegetation_decline(
                uid, ivp_history, period,
                cfg=acfg["vegetation_decline"],
                uncertainty_threshold=unc_thr,
            )
            if alert is not None and alert.severity >= min_severity:
                all_alerts.append(alert)

        # ── 2. Thermal stress (IET single-period) ────────────────────────────
        iet_val = _get_scalar(iet_df, uid, "value")
        iet_unc = _get_scalar(iet_df, uid, "uncertainty")
        iet_thr = float(acfg["thermal_stress"]["iet_threshold"])
        alert = _detect_single_period(
            uid, period, iet_val, iet_unc,
            alert_type=ALERT_THERMAL_STRESS,
            threshold=iet_thr,
            above=True,
            indicator_label="IET",
            max_excess_for_full_severity=round(1.0 - iet_thr, 4),
            uncertainty_threshold=unc_thr,
        )
        if alert is not None and alert.severity >= min_severity:
            all_alerts.append(alert)

        # ── 3. Moisture stress (IEH single-period) ───────────────────────────
        ieh_val = _get_scalar(ieh_df, uid, "value")
        ieh_unc = _get_scalar(ieh_df, uid, "uncertainty")
        ieh_thr = float(acfg["moisture_stress"]["ieh_threshold"])
        alert = _detect_single_period(
            uid, period, ieh_val, ieh_unc,
            alert_type=ALERT_MOISTURE_STRESS,
            threshold=ieh_thr,
            above=True,
            indicator_label="IEH",
            max_excess_for_full_severity=round(1.0 - ieh_thr, 4),
            uncertainty_threshold=unc_thr,
        )
        if alert is not None and alert.severity >= min_severity:
            all_alerts.append(alert)

        # ── 4. Composite critical (IEP single-period) ─────────────────────────
        iep_val = _get_scalar(iep_df, uid, "value")
        iep_unc = _get_scalar(iep_df, uid, "uncertainty")
        iep_thr = float(acfg["composite_critical"]["iep_threshold"])
        alert = _detect_single_period(
            uid, period, iep_val, iep_unc,
            alert_type=ALERT_COMPOSITE_CRITICAL,
            threshold=iep_thr,
            above=False,   # IEP is health-direction: LOW value = critical
            indicator_label="IEP",
            max_excess_for_full_severity=round(iep_thr, 4),
            uncertainty_threshold=unc_thr,
        )
        if alert is not None and alert.severity >= min_severity:
            all_alerts.append(alert)

    all_alerts.sort(key=lambda a: a.priority_score, reverse=True)

    logger.info(
        "[%s] Alerts — %d total (%d VEGETATION_DECLINE, %d THERMAL_STRESS, "
        "%d MOISTURE_STRESS, %d COMPOSITE_CRITICAL); %d need verification",
        period,
        len(all_alerts),
        sum(1 for a in all_alerts if a.alert_type == ALERT_VEGETATION_DECLINE),
        sum(1 for a in all_alerts if a.alert_type == ALERT_THERMAL_STRESS),
        sum(1 for a in all_alerts if a.alert_type == ALERT_MOISTURE_STRESS),
        sum(1 for a in all_alerts if a.alert_type == ALERT_COMPOSITE_CRITICAL),
        sum(1 for a in all_alerts if a.needs_verification),
    )

    return all_alerts


# ── Output serialisation ──────────────────────────────────────────────────────


def _alerts_to_df(alerts: list[Alert]) -> pd.DataFrame:
    """Convert a list of Alert objects to a flat DataFrame for export."""
    if not alerts:
        return pd.DataFrame()
    rows = []
    for a in alerts:
        row = asdict(a)
        row["evidence_json"] = json.dumps(a.evidence, ensure_ascii=False)
        row.pop("evidence")
        rows.append(row)
    return pd.DataFrame(rows)


def _build_priority_zones(alerts_df: pd.DataFrame) -> pd.DataFrame:
    """
    Collapse to one row per huerto: the worst alert and the maximum
    priority_score across all alert types.

    This produces a concise "ranked priority zones for field inspection" table.
    """
    if alerts_df.empty:
        return pd.DataFrame()

    # Worst alert per unit = highest priority_score row.
    idx_max = alerts_df.groupby("unit_id")["priority_score"].idxmax()
    worst = alerts_df.loc[idx_max].copy()

    # Aggregate additional context columns across all alerts for the unit.
    agg = alerts_df.groupby("unit_id").agg(
        n_alerts=("alert_type", "count"),
        alert_types=("alert_type", lambda s: "|".join(sorted(s.unique()))),
        max_severity=("severity", "max"),
        max_uncertainty=("uncertainty", "max"),
        any_needs_verification=("needs_verification", "any"),
    ).reset_index()

    priority = worst[["unit_id", "priority_score", "why"]].merge(agg, on="unit_id")
    priority = priority.sort_values("priority_score", ascending=False).reset_index(drop=True)
    priority.insert(0, "rank", priority.index + 1)

    return priority


# ── Output writers ────────────────────────────────────────────────────────────


def write_outputs(
    alerts: list[Alert],
    huertos: gpd.GeoDataFrame,
    period: str,
    ind_config: dict,
) -> dict[str, Path]:
    """
    Write alert outputs to ``data/outputs/alerts/``.

    Four files are produced for each period:
    *  GeoPackage — all alerts spatially joined to huerto geometries (EPSG:4326)
    *  GeoJSON    — same content, for web delivery
    *  CSV        — flat table of all alerts (no geometry)
    *  Priority-zones CSV — one row per huerto, ranked by priority_score

    Returns
    -------
    dict[str, Path]
        Keys: 'gpkg', 'geojson', 'csv', 'priority_csv'.
    """
    out_dir_str = ind_config.get("alerts", {}).get("output_dir", "data/outputs/alerts")
    out_dir = _ROOT / out_dir_str
    out_dir.mkdir(parents=True, exist_ok=True)

    alerts_df = _alerts_to_df(alerts)
    paths: dict[str, Path] = {}

    # ── CSV (all alerts, no geometry) ─────────────────────────────────────────
    csv_path = out_dir / f"alerts_{period}.csv"
    alerts_df.to_csv(csv_path, index=False, encoding="utf-8")
    paths["csv"] = csv_path
    logger.info("[%s] Alerts CSV written: %s (%d rows)", period, csv_path.name, len(alerts_df))

    # ── Priority zones CSV ────────────────────────────────────────────────────
    pz_df = _build_priority_zones(alerts_df)
    pz_path = out_dir / f"priority_zones_{period}.csv"
    pz_df.to_csv(pz_path, index=False, encoding="utf-8")
    paths["priority_csv"] = pz_path
    logger.info(
        "[%s] Priority zones CSV written: %s (%d huertos with alerts)",
        period, pz_path.name, len(pz_df),
    )

    # ── Spatial outputs (GeoPackage + GeoJSON) ───────────────────────────────
    if huertos.empty or alerts_df.empty:
        logger.info("[%s] No huerto geometry or no alerts — skipping spatial outputs.", period)
        return paths

    geo = huertos[[_UNIT_ID_COL, "geometry"]].copy()
    if geo.crs is None or geo.crs.to_string() != _OUTPUT_CRS:
        geo = geo.to_crs(_OUTPUT_CRS)

    # Join each alert row to its huerto geometry (one-to-many: multiple alerts per huerto).
    gdf = geo.merge(alerts_df, left_on=_UNIT_ID_COL, right_on="unit_id", how="inner")
    gdf = gdf.sort_values("priority_score", ascending=False).reset_index(drop=True)

    gpkg_path = out_dir / f"alerts_{period}.gpkg"
    gdf.to_file(gpkg_path, driver="GPKG", layer=f"alerts_{period}")
    paths["gpkg"] = gpkg_path
    logger.info("[%s] Alerts GeoPackage written: %s", period, gpkg_path.name)

    geojson_path = out_dir / f"alerts_{period}.geojson"
    gdf.to_file(geojson_path, driver="GeoJSON")
    paths["geojson"] = geojson_path
    logger.info("[%s] Alerts GeoJSON written: %s", period, geojson_path.name)

    return paths


# ── Summary printer ───────────────────────────────────────────────────────────


def print_summary(alerts: list[Alert], period: str) -> None:
    """Print a compact alert summary to stdout for operator review."""
    if not alerts:
        print(f"\n[{period}] No alerts above threshold.\n")
        return

    alerts_df = _alerts_to_df(alerts)
    pz = _build_priority_zones(alerts_df)

    print(f"\n{'='*70}")
    print(f"  ALERT SUMMARY — {period}  ({len(alerts)} alerts across {len(pz)} huertos)")
    print(f"{'='*70}")
    print(f"  {'RANK':<5} {'UNIT':<14} {'ALERTS':<40} {'PRIORITY':>8}  {'VERIFY?'}")
    print(f"  {'-'*5} {'-'*14} {'-'*40} {'-'*8}  {'-'*7}")
    for _, row in pz.iterrows():
        types_str = row["alert_types"].replace("|", " / ")[:38]
        verify = "YES ⚠" if row["any_needs_verification"] else "no"
        print(
            f"  {int(row['rank']):<5} {row['unit_id']:<14} {types_str:<40} "
            f"{row['priority_score']:>8.3f}  {verify}"
        )
    print(f"{'='*70}\n")


# ── Batch runner ──────────────────────────────────────────────────────────────


def run(
    period: str,
    config: dict,
    ind_config: dict | None = None,
    *,
    min_severity: float = 0.0,
    print_to_stdout: bool = False,
) -> dict[str, Path]:
    """
    Compute and write alerts for one month.

    IVP, IEH, IET, and IEP Parquet files must already exist for *period*.
    Run the individual indicator modules and composite.py first.

    Parameters
    ----------
    period : str
        YYYY-MM.
    config : dict
        Main config.yaml (for paths / CRS).
    ind_config : dict | None
        Loaded indicators.yaml; loaded from default path if None.
    min_severity : float
        Discard alerts with severity below this value.
    print_to_stdout : bool
        Print a human-readable summary after writing files.
    """
    if ind_config is None:
        ind_config = load_indicators_config()

    huertos = _load_huertos()
    if huertos.empty:
        logger.warning("[%s] No huerto layer — alert geometries will be skipped.", period)

    alerts = compute(period, huertos if not huertos.empty else gpd.GeoDataFrame(), ind_config,
                     min_severity=min_severity)

    if not alerts:
        logger.info("[%s] No alerts above min_severity=%.2f.", period, min_severity)
        # Still write empty outputs so downstream jobs can rely on file existence.

    if print_to_stdout:
        print_summary(alerts, period)

    return write_outputs(alerts, huertos, period, ind_config)


# ── CLI ───────────────────────────────────────────────────────────────────────


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m palmeral.indicators.alerts",
        description=(
            "Generate ranked field-inspection alert table for the Palmeral de Elche. "
            "Requires IVP, IEH, IET, and IEP to have been computed first."
        ),
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--period", metavar="YYYY-MM", help="Single month to process.")
    group.add_argument("--start",  metavar="YYYY-MM", help="Start of date range.")
    parser.add_argument("--end",   metavar="YYYY-MM", default=None,
        help="End of date range (inclusive). Defaults to --start.")
    parser.add_argument("--min-severity", dest="min_severity", type=float, default=0.0,
        metavar="0.0–1.0",
        help="Discard alerts below this severity (default: 0.0 = keep all).")
    parser.add_argument("--summary", action="store_true",
        help="Print a human-readable alert summary to stdout after writing files.")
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
            paths = run(
                period, config, ind_config,
                min_severity=args.min_severity,
                print_to_stdout=args.summary,
            )
            if paths:
                logger.info(
                    "[%s] Alerts complete: %s",
                    period, ", ".join(p.name for p in paths.values()),
                )
        except Exception:
            logger.exception("Alert computation failed for %s", period)
            if len(periods) == 1:
                sys.exit(1)


if __name__ == "__main__":
    main()
