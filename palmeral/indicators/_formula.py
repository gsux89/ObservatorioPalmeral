"""
palmeral.indicators._formula
============================
Shared scoring primitives for all composite indicator modules.

All functions are pure (no I/O, no global state) so they are trivially testable.

Scoring conventions
-------------------
*  A "score" is always in [0, 1] after ``clip_01``.
*  Missing (None / NaN) inputs are represented as ``None`` throughout;
   never as ``float('nan')`` in function arguments.
*  Weights must sum to 1.0 and are provided by the caller (read from
   ``config/indicators.yaml``).  Use ``validate_weights`` before calling
   ``weighted_score``.

Uncertainty model
-----------------
Uncertainty is in [0, 1] where 0 = fully reliable, 1 = unusable.

Two independent penalties are combined:

  1. *Missing-input penalty* — proportional to the total weight of
     components that returned None.  A component with weight 0.30 that
     is missing contributes 0.30 × MISSING_WEIGHT_FACTOR to uncertainty.

  2. *Pixel-coverage penalty* — rises linearly from 0 (at or above
     ``min_valid_pixels``) to PIXEL_PENALTY_MAX (at 0 valid pixels).

Constants at the bottom of this file document the penalty coefficients;
they are intentionally NOT in config (they are internal plumbing, not
domain thresholds).
"""

from __future__ import annotations

import math

# ── Internal penalty constants ────────────────────────────────────────────────
# How much 100% missing weight contributes to uncertainty (max 1.0).
_MISSING_WEIGHT_FACTOR: float = 0.80
# Maximum additional uncertainty from having 0 valid pixels.
_PIXEL_PENALTY_MAX: float = 0.20


# ── Basic arithmetic ──────────────────────────────────────────────────────────


def clip_01(value: float) -> float:
    """Clamp *value* to [0, 1]."""
    return min(1.0, max(0.0, float(value)))


def normalize_linear(
    value: float,
    lo: float,
    hi: float,
    *,
    invert: bool = False,
) -> float:
    """
    Linearly map *value* from [lo, hi] to [0, 1], then clip.

    Parameters
    ----------
    value : float
    lo, hi : float
        The physical range.  Values outside are clipped.
    invert : bool
        If True, high raw value maps to 0 and low maps to 1 (stress direction).

    Returns
    -------
    float
        Score in [0, 1].
    """
    if hi == lo:
        return 0.5
    score = (value - lo) / (hi - lo)
    if invert:
        score = 1.0 - score
    return clip_01(score)


def normalize_anomaly(
    anomaly: float,
    scale: float,
    *,
    invert: bool = False,
    neutral: float = 0.5,
) -> float:
    """
    Map a signed anomaly to [0, 1] around a neutral midpoint.

    The formula is::

        score = clip_01(anomaly / (2 · scale) + neutral)

    At ``anomaly = 0`` → ``neutral`` (typically 0.5).
    At ``anomaly = +scale`` → ``neutral + 0.5``.
    At ``anomaly = -scale`` → ``neutral − 0.5``.

    Parameters
    ----------
    anomaly : float
        Raw anomaly in natural units.
    scale : float
        Half-range (≈ 1 σ).  Must be > 0.
    invert : bool
        If True, negate the anomaly before mapping (stress direction: a
        negative anomaly should produce a high stress score).
    neutral : float
        Score when anomaly = 0.  Default 0.5.
    """
    if scale <= 0:
        raise ValueError(f"scale must be positive, got {scale}")
    if invert:
        anomaly = -anomaly
    return clip_01(anomaly / (2.0 * scale) + neutral)


# ── Weight management ─────────────────────────────────────────────────────────


def validate_weights(weights: dict[str, float], *, tol: float = 1e-6) -> None:
    """
    Raise ``ValueError`` if the weights dict is malformed.

    Checks
    ------
    *  All values are non-negative.
    *  Sum is within *tol* of 1.0.
    """
    if not weights:
        raise ValueError("weights dict is empty")
    for k, v in weights.items():
        if v < 0:
            raise ValueError(f"Weight '{k}' is negative: {v}")
    total = sum(weights.values())
    if abs(total - 1.0) > tol:
        raise ValueError(
            f"Weights do not sum to 1.0 (got {total:.6f}). "
            f"Keys: {list(weights)}"
        )


def redistribute_weights(
    weights: dict[str, float],
    available: dict[str, bool],
) -> dict[str, float]:
    """
    Return a new weight dict with missing-component weights redistributed
    proportionally among the available components.

    Parameters
    ----------
    weights : dict[str, float]
        Original weights (should sum to 1.0).
    available : dict[str, bool]
        Maps each weight key to True if a valid score exists.

    Returns
    -------
    dict[str, float]
        Adjusted weights for the available components.  Empty dict if no
        component is available (indicator cannot be computed).
    """
    avail_weights = {k: v for k, v in weights.items() if available.get(k, False)}
    total = sum(avail_weights.values())
    if total == 0:
        return {}
    return {k: v / total for k, v in avail_weights.items()}


# ── Score aggregation ─────────────────────────────────────────────────────────


def weighted_score(
    scores: dict[str, float | None],
    weights: dict[str, float],
) -> float | None:
    """
    Compute a weighted average of component scores, ignoring None values.

    The caller is expected to have already called ``redistribute_weights``
    so that the sum of the provided *weights* covers only the available
    components.

    Returns ``None`` if no component has a non-None score.
    """
    total_w = 0.0
    total_s = 0.0
    for key, score in scores.items():
        if score is None:
            continue
        w = weights.get(key, 0.0)
        total_s += w * score
        total_w += w
    if total_w == 0:
        return None
    return clip_01(total_s / total_w)


# ── Uncertainty ───────────────────────────────────────────────────────────────


def compute_uncertainty(
    weights: dict[str, float],
    available: dict[str, bool],
    n_valid_pixels: int,
    min_valid_pixels: int,
) -> float:
    """
    Combine missing-input and pixel-coverage penalties into a [0, 1] uncertainty.

    Formula::

        missing_penalty = sum(w for k, w in weights if not available[k])
                          × _MISSING_WEIGHT_FACTOR
        pixel_penalty   = max(0, 1 − n_valid_pixels / min_valid_pixels)
                          × _PIXEL_PENALTY_MAX
        uncertainty     = clip_01(missing_penalty + pixel_penalty)

    Parameters
    ----------
    weights : dict[str, float]
        Original (un-redistributed) weights for all components.
    available : dict[str, bool]
        True for each component whose score is non-None.
    n_valid_pixels : int
        The *minimum* valid-pixel count across all spectral inputs.
    min_valid_pixels : int
        Threshold from config (e.g. 5 for NDVI, 1 for LST).
    """
    missing_w = sum(v for k, v in weights.items() if not available.get(k, False))
    missing_penalty = missing_w * _MISSING_WEIGHT_FACTOR

    if min_valid_pixels > 0:
        pixel_frac = max(0.0, 1.0 - n_valid_pixels / min_valid_pixels)
    else:
        pixel_frac = 0.0
    pixel_penalty = pixel_frac * _PIXEL_PENALTY_MAX

    return clip_01(missing_penalty + pixel_penalty)


# ── Config loader ─────────────────────────────────────────────────────────────


def load_indicators_config(path: str | None = None) -> dict:
    """
    Load and return ``config/indicators.yaml``.

    Parameters
    ----------
    path : str | None
        Override the default path (useful in tests).
    """
    import yaml
    from pathlib import Path

    default = Path(__file__).resolve().parents[2] / "config" / "indicators.yaml"
    cfg_path = Path(path) if path else default

    if not cfg_path.exists():
        raise FileNotFoundError(
            f"indicators.yaml not found at {cfg_path}. "
            "Ensure config/indicators.yaml exists in the project root."
        )
    with cfg_path.open() as fh:
        return yaml.safe_load(fh)


# ── CLI: weight validation ────────────────────────────────────────────────────


def _validate_config(cfg: dict) -> None:
    """Validate all weight groups in the indicators config."""
    sections = {
        "vitality": ["ndvi_level", "ndvi_anomaly", "ndmi"],
        "water_stress": ["ndmi", "ndre", "precip_anomaly", "sm_anomaly"],
        "thermal_stress": ["lst_spatial", "lst_temporal"],
    }
    all_ok = True
    for section, keys in sections.items():
        weights = cfg.get(section, {}).get("weights", {})
        try:
            validate_weights({k: weights[k] for k in keys})
            print(f"  ✓  {section}: weights sum to 1.0")
        except (KeyError, ValueError) as exc:
            print(f"  ✗  {section}: {exc}")
            all_ok = False
    if not all_ok:
        raise SystemExit(1)
    print("All indicator weight groups are valid.")


if __name__ == "__main__":
    import sys
    argv = sys.argv[1:]
    if "--validate" in argv:
        cfg = load_indicators_config()
        _validate_config(cfg)
    else:
        print("Usage: python -m palmeral.indicators._formula --validate")
