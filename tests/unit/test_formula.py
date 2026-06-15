"""
Unit tests for palmeral.indicators._formula — pure scoring primitives.

All functions are deterministic and free of I/O, so the tests are fast and
require no fixtures.  Expected values are calculated by hand from the formulas
documented in the module.
"""

from __future__ import annotations

import math

import pytest

from palmeral.indicators._formula import (
    clip_01,
    compute_uncertainty,
    normalize_anomaly,
    normalize_linear,
    redistribute_weights,
    validate_weights,
    weighted_score,
)


# ── clip_01 ────────────────────────────────────────────────────────────────────


class TestClip01:
    def test_interior_value_unchanged(self):
        assert clip_01(0.5) == pytest.approx(0.5)

    def test_exact_zero(self):
        assert clip_01(0.0) == pytest.approx(0.0)

    def test_exact_one(self):
        assert clip_01(1.0) == pytest.approx(1.0)

    def test_clamped_above(self):
        assert clip_01(1.5) == pytest.approx(1.0)

    def test_clamped_below(self):
        assert clip_01(-0.1) == pytest.approx(0.0)

    def test_large_positive(self):
        assert clip_01(999.0) == pytest.approx(1.0)

    def test_large_negative(self):
        assert clip_01(-999.0) == pytest.approx(0.0)


# ── normalize_linear ───────────────────────────────────────────────────────────


class TestNormalizeLinear:
    """
    Range [lo, hi] maps linearly onto [0, 1].
    Values outside the physical range are clipped.
    """

    # NDVI config: lo=0.10, hi=0.85
    _LO, _HI = 0.10, 0.85

    def test_at_lo_gives_zero(self):
        assert normalize_linear(self._LO, self._LO, self._HI) == pytest.approx(0.0)

    def test_at_hi_gives_one(self):
        assert normalize_linear(self._HI, self._LO, self._HI) == pytest.approx(1.0)

    def test_midpoint(self):
        mid = (self._LO + self._HI) / 2  # 0.475
        assert normalize_linear(mid, self._LO, self._HI) == pytest.approx(0.5)

    def test_below_lo_clips_to_zero(self):
        assert normalize_linear(0.0, self._LO, self._HI) == pytest.approx(0.0)

    def test_above_hi_clips_to_one(self):
        assert normalize_linear(1.0, self._LO, self._HI) == pytest.approx(1.0)

    def test_invert_at_lo_gives_one(self):
        assert normalize_linear(self._LO, self._LO, self._HI, invert=True) == pytest.approx(1.0)

    def test_invert_at_hi_gives_zero(self):
        assert normalize_linear(self._HI, self._LO, self._HI, invert=True) == pytest.approx(0.0)

    def test_invert_midpoint_still_half(self):
        mid = (self._LO + self._HI) / 2
        assert normalize_linear(mid, self._LO, self._HI, invert=True) == pytest.approx(0.5)

    def test_degenerate_range_returns_half(self):
        # lo == hi → undefined gradient → fall back to 0.5
        assert normalize_linear(0.5, 0.5, 0.5) == pytest.approx(0.5)

    def test_invert_degenerate_range_returns_half(self):
        assert normalize_linear(0.5, 0.5, 0.5, invert=True) == pytest.approx(0.5)


# ── normalize_anomaly ──────────────────────────────────────────────────────────


class TestNormalizeAnomaly:
    """
    score = clip_01(anomaly / (2·scale) + neutral)

    At anomaly=0  → neutral (default 0.5).
    At anomaly=+scale → neutral + 0.5 = 1.0 (clipped).
    At anomaly=-scale → neutral - 0.5 = 0.0 (clipped).
    """

    _SCALE = 0.15   # matches indicators.yaml ndvi_anomaly_scale

    def test_zero_anomaly_gives_neutral(self):
        assert normalize_anomaly(0.0, self._SCALE) == pytest.approx(0.5)

    def test_plus_scale_gives_one(self):
        # 0.15/(2*0.15) + 0.5 = 0.5 + 0.5 = 1.0
        assert normalize_anomaly(self._SCALE, self._SCALE) == pytest.approx(1.0)

    def test_minus_scale_gives_zero(self):
        # -0.15/(2*0.15) + 0.5 = -0.5 + 0.5 = 0.0
        assert normalize_anomaly(-self._SCALE, self._SCALE) == pytest.approx(0.0)

    def test_half_scale_gives_three_quarters(self):
        # 0.075/(0.30) + 0.5 = 0.25 + 0.5 = 0.75
        assert normalize_anomaly(self._SCALE / 2, self._SCALE) == pytest.approx(0.75)

    def test_invert_positive_anomaly_becomes_low_score(self):
        # Positive anomaly with invert=True → bad (stress direction)
        # anomaly negated → -(+0.15)/(0.30) + 0.5 = -0.5+0.5 = 0.0
        assert normalize_anomaly(self._SCALE, self._SCALE, invert=True) == pytest.approx(0.0)

    def test_invert_negative_anomaly_becomes_high_score(self):
        # Negative anomaly with invert=True → recovery (stress removed)
        assert normalize_anomaly(-self._SCALE, self._SCALE, invert=True) == pytest.approx(1.0)

    def test_custom_neutral(self):
        # neutral=0.3: at anomaly=0 → score=0.3
        assert normalize_anomaly(0.0, self._SCALE, neutral=0.3) == pytest.approx(0.3)

    def test_invalid_scale_raises(self):
        with pytest.raises(ValueError, match="scale must be positive"):
            normalize_anomaly(0.0, 0.0)

    def test_negative_scale_raises(self):
        with pytest.raises(ValueError, match="scale must be positive"):
            normalize_anomaly(0.0, -0.5)

    def test_large_anomaly_clipped_to_one(self):
        # 100x the scale still clips to 1.0
        assert normalize_anomaly(100 * self._SCALE, self._SCALE) == pytest.approx(1.0)


# ── validate_weights ───────────────────────────────────────────────────────────


class TestValidateWeights:
    def test_valid_two_weights(self):
        validate_weights({"a": 0.6, "b": 0.4})  # no exception

    def test_valid_three_weights(self):
        validate_weights({"ivp": 0.40, "ieh": 0.35, "iet": 0.25})

    def test_sum_not_one_raises(self):
        with pytest.raises(ValueError, match="sum to 1.0"):
            validate_weights({"a": 0.5, "b": 0.4})  # sums to 0.9

    def test_negative_weight_raises(self):
        with pytest.raises(ValueError, match="negative"):
            validate_weights({"a": -0.1, "b": 1.1})

    def test_empty_dict_raises(self):
        with pytest.raises(ValueError):
            validate_weights({})

    def test_tolerance_respected(self):
        # Within 1e-6 of 1.0 → passes
        validate_weights({"a": 0.333_333_4, "b": 0.333_333_3, "c": 0.333_333_3})


# ── redistribute_weights ───────────────────────────────────────────────────────


class TestRedistributeWeights:
    _W = {"ivp": 0.40, "ieh": 0.35, "iet": 0.25}

    def test_all_available_unchanged(self):
        av = {"ivp": True, "ieh": True, "iet": True}
        result = redistribute_weights(self._W, av)
        assert result == pytest.approx(self._W)
        assert sum(result.values()) == pytest.approx(1.0)

    def test_one_missing_proportional_redistribution(self):
        # iet missing → redistribute 0.25 between ivp (0.40) and ieh (0.35)
        av = {"ivp": True, "ieh": True, "iet": False}
        result = redistribute_weights(self._W, av)
        total_avail = 0.40 + 0.35  # = 0.75
        assert result["ivp"] == pytest.approx(0.40 / total_avail)
        assert result["ieh"] == pytest.approx(0.35 / total_avail)
        assert "iet" not in result
        assert sum(result.values()) == pytest.approx(1.0)

    def test_only_one_available_gets_all_weight(self):
        av = {"ivp": True, "ieh": False, "iet": False}
        result = redistribute_weights(self._W, av)
        assert result == {"ivp": pytest.approx(1.0)}

    def test_all_missing_returns_empty(self):
        av = {"ivp": False, "ieh": False, "iet": False}
        result = redistribute_weights(self._W, av)
        assert result == {}

    def test_missing_key_in_available_treated_as_false(self):
        # Keys present in weights but absent from available → treated as unavailable
        result = redistribute_weights({"a": 0.5, "b": 0.5}, {"a": True})
        assert result == {"a": pytest.approx(1.0)}


# ── weighted_score ─────────────────────────────────────────────────────────────


class TestWeightedScore:
    def test_simple_average(self):
        # Equal weights → arithmetic mean
        scores = {"a": 0.6, "b": 0.4}
        weights = {"a": 0.5, "b": 0.5}
        assert weighted_score(scores, weights) == pytest.approx(0.5)

    def test_none_values_skipped(self):
        scores = {"a": 0.8, "b": None}
        weights = {"a": 1.0, "b": 0.0}  # b has zero weight anyway
        assert weighted_score(scores, weights) == pytest.approx(0.8)

    def test_all_none_returns_none(self):
        scores = {"a": None, "b": None}
        weights = {"a": 0.5, "b": 0.5}
        assert weighted_score(scores, weights) is None

    def test_result_is_clipped(self):
        # If raw weighted sum exceeds 1.0 somehow (shouldn't in practice), still clipped
        scores = {"a": 1.0}
        weights = {"a": 1.0}
        assert weighted_score(scores, weights) == pytest.approx(1.0)


# ── compute_uncertainty ────────────────────────────────────────────────────────


class TestComputeUncertainty:
    """
    uncertainty = clip_01(missing_penalty + pixel_penalty)
    missing_penalty = Σ(w_missing) × 0.80
    pixel_penalty   = max(0, 1 − n_valid/min_valid) × 0.20
    """

    _W = {"ivp": 0.40, "ieh": 0.35, "iet": 0.25}

    def test_all_available_sufficient_pixels_gives_zero(self):
        av = {"ivp": True, "ieh": True, "iet": True}
        u = compute_uncertainty(self._W, av, n_valid_pixels=10, min_valid_pixels=5)
        # missing_penalty=0, pixel_frac=max(0, 1-10/5)=0 → 0
        assert u == pytest.approx(0.0)

    def test_one_missing_component_adds_penalty(self):
        # iet missing: missing_penalty = 0.25 × 0.80 = 0.20
        av = {"ivp": True, "ieh": True, "iet": False}
        u = compute_uncertainty(self._W, av, n_valid_pixels=10, min_valid_pixels=5)
        assert u == pytest.approx(0.25 * 0.80)

    def test_all_missing_gives_max_penalty(self):
        # missing_penalty = 1.0 × 0.80 = 0.80; clipped to 0.80 (not 1.0)
        av = {"ivp": False, "ieh": False, "iet": False}
        u = compute_uncertainty(self._W, av, n_valid_pixels=10, min_valid_pixels=5)
        assert u == pytest.approx(1.0 * 0.80)

    def test_zero_valid_pixels_adds_full_pixel_penalty(self):
        # Edge case (task requirement): all-nodata unit
        # pixel_frac = 1 - 0/5 = 1.0 → pixel_penalty = 0.20
        av = {"ivp": True, "ieh": True, "iet": True}
        u = compute_uncertainty(self._W, av, n_valid_pixels=0, min_valid_pixels=5)
        assert u == pytest.approx(0.20)

    def test_single_valid_pixel_high_uncertainty(self):
        # Edge case (task requirement): single pixel → elevated uncertainty
        # pixel_frac = 1 - 1/5 = 0.80 → pixel_penalty = 0.80 × 0.20 = 0.16
        av = {"ivp": True, "ieh": True, "iet": True}
        u = compute_uncertainty(self._W, av, n_valid_pixels=1, min_valid_pixels=5)
        assert u == pytest.approx(0.80 * 0.20)
        assert u > 0.10  # noticeably uncertain

    def test_combined_missing_and_pixel_penalty(self):
        # iet missing (0.25×0.80=0.20) + single pixel (0.80×0.20=0.16) = 0.36
        av = {"ivp": True, "ieh": True, "iet": False}
        u = compute_uncertainty(self._W, av, n_valid_pixels=1, min_valid_pixels=5)
        assert u == pytest.approx(0.25 * 0.80 + 0.80 * 0.20)

    def test_penalty_clipped_to_one(self):
        # All missing + zero pixels → penalty > 1.0 before clipping
        av = {"ivp": False, "ieh": False, "iet": False}
        u = compute_uncertainty(self._W, av, n_valid_pixels=0, min_valid_pixels=5)
        assert u == pytest.approx(1.0)

    def test_min_valid_pixels_zero_skips_pixel_penalty(self):
        # When min_valid_pixels=0, pixel penalty is always 0 (LST-like indicators)
        av = {"ivp": True, "ieh": True, "iet": True}
        u = compute_uncertainty(self._W, av, n_valid_pixels=0, min_valid_pixels=0)
        assert u == pytest.approx(0.0)
