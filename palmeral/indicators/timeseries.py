"""
palmeral.indicators.timeseries
==============================
Manage long-format Parquet time-series that accumulate monthly per-huerto
indicator records across all processed periods.

Each indicator has one canonical file:
    data/processed/timeseries/timeseries_{variable}_{source}_monthly_huerto.parquet

Files are append-on-reprocess: when a period is recomputed, its existing rows
are replaced (not duplicated) by the newest run.  The key is the tuple
(unit_id, indicator_code, period).

Parquet is the canonical format because:
  - the time-series will grow to O(huertos × months) rows over years
  - column-oriented storage makes per-huerto trend queries fast
  - pyarrow is already a transitive dependency of geopandas

No geometry is stored here — join to the huerto layer via unit_id when
spatial visualisation is needed.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)

_ROOT = Path(__file__).resolve().parents[2]
_TIMESERIES_DIR = _ROOT / "data" / "processed" / "timeseries"
_KEY_COLS = ("unit_id", "indicator_code", "period")


# ── Path helpers ──────────────────────────────────────────────────────────────


def timeseries_path(variable: str, source: str) -> Path:
    """
    Return the canonical Parquet path for a variable/source pair.

    Parameters
    ----------
    variable : str
        Lower-case variable name: 'ndvi', 'ndwi', 'lst'.
    source : str
        Source abbreviation following the naming convention: 's2', 'l89', etc.

    Returns
    -------
    Path
        e.g. ``data/processed/timeseries/timeseries_ndvi_s2_monthly_huerto.parquet``
    """
    return _TIMESERIES_DIR / f"timeseries_{variable}_{source}_monthly_huerto.parquet"


# ── I/O ───────────────────────────────────────────────────────────────────────


def append_monthly(
    new_records: pd.DataFrame,
    path: Path,
    key_cols: tuple[str, ...] = _KEY_COLS,
) -> None:
    """
    Append *new_records* to the long-format Parquet file at *path*.

    Existing rows whose (unit_id, indicator_code, period) match an incoming
    record are removed before writing, so reprocessing a period overwrites
    rather than duplicates.

    Parameters
    ----------
    new_records : pd.DataFrame
        Must contain at minimum the columns in *key_cols*.
    path : Path
        Destination Parquet file (created if it does not exist).
    key_cols : tuple[str, ...]
        Column(s) that uniquely identify one record.
    """
    path.parent.mkdir(parents=True, exist_ok=True)

    if path.exists():
        existing = pd.read_parquet(path)
        incoming_keys = set(new_records[list(key_cols)].itertuples(index=False, name=None))
        mask = existing[list(key_cols)].apply(
            lambda row: tuple(row) in incoming_keys, axis=1
        )
        existing = existing[~mask]
        combined = pd.concat([existing, new_records], ignore_index=True)
    else:
        combined = new_records.copy()

    sort_cols = [c for c in ["period", "unit_id", "indicator_code"] if c in combined.columns]
    combined = combined.sort_values(sort_cols).reset_index(drop=True)

    combined.to_parquet(path, index=False, engine="pyarrow", compression="snappy")
    logger.info("Timeseries updated: %s (%d rows total)", path.name, len(combined))


def load_timeseries(path: Path) -> pd.DataFrame:
    """
    Load a long-format Parquet time-series.

    Returns an empty DataFrame (not an error) when the file does not yet exist,
    so callers can safely attempt to load before any data has been processed.
    """
    if not path.exists():
        return pd.DataFrame()
    return pd.read_parquet(path)


# ── Baseline helpers (used by lst.py for anomaly computation) ─────────────────


def compute_rolling_baseline(
    ts: pd.DataFrame,
    value_col: str = "value",
    window_months: int = 36,
    min_periods: int = 12,
) -> pd.DataFrame:
    """
    Compute a rolling baseline mean and std per unit_id.

    Rows are sorted by period before windowing.  The result is left-joined
    back to *ts* so each row gets the baseline statistics computed from
    the *preceding* window (exclusive of the current period).

    Parameters
    ----------
    ts : pd.DataFrame
        Long-format timeseries with columns: unit_id, period, *value_col*.
    value_col : str
        Column containing the numeric value.
    window_months : int
        Rolling window size in months (default 36 = 3 years).
    min_periods : int
        Minimum number of non-NaN values required to compute a baseline.
        Rows with fewer observations get NaN for baseline columns.

    Returns
    -------
    pd.DataFrame
        Input with added columns: ``baseline_mean``, ``baseline_std``.
    """
    if ts.empty:
        ts["baseline_mean"] = pd.NA
        ts["baseline_std"] = pd.NA
        return ts

    ts = ts.sort_values(["unit_id", "period"]).copy()

    def _rolling(group: pd.DataFrame) -> pd.DataFrame:
        vals = group[value_col]
        # Shift by 1 so baseline excludes current observation
        group["baseline_mean"] = (
            vals.shift(1)
            .rolling(window=window_months, min_periods=min_periods)
            .mean()
        )
        group["baseline_std"] = (
            vals.shift(1)
            .rolling(window=window_months, min_periods=min_periods)
            .std()
        )
        return group

    return ts.groupby("unit_id", group_keys=False).apply(_rolling)
