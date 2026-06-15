"""
Unit tests for palmeral.indicators.composite — IEP scoring and status logic.

We test the private helpers _score_row and _classify_status directly, since
they encapsulate all the domain formulas.  The full compute() function is an
integration concern (requires Parquet files) and is covered in test_validation.py
via the indicator_parquet fixture.

IEP formula:
    IEP = w_ivp · IVP + w_ieh · (1 − IEH) + w_iet · (1 − IET)

Uncertainty:
    uncertainty = clip_01(max(u_IVP, u_IEH, u_IET) + Σ(missing_weights) × 0.80)

Status thresholds (from indicators.yaml):
    good    IEP ≥ 0.70
    watch   IEP ≥ 0.50
    concern IEP ≥ 0.30
    critical IEP < 0.30
"""

from __future__ import annotations

import math

import pytest

from palmeral.indicators.composite import _classify_status, _score_row

# Default weights from indicators.yaml — must sum to 1.0
_WEIGHTS = {"ivp": 0.40, "ieh": 0.35, "iet": 0.25}
_STATUS_THR = {"good": 0.70, "watch": 0.50, "concern": 0.30}


# ── _score_row ─────────────────────────────────────────────────────────────────


class TestScoreRow:
    def test_all_components_healthy(self):
        # IVP=0.8 (vital), IEH=0.2 (low stress), IET=0.1 (low heat)
        # IEP = 0.40·0.8 + 0.35·(1−0.2) + 0.25·(1−0.1)
        #      = 0.320 + 0.280 + 0.225 = 0.825
        result = _score_row(0.8, 0.2, 0.1, 0.05, 0.05, 0.05, weights=_WEIGHTS)
        assert result["iep"] == pytest.approx(0.825)
        assert result["uncertainty"] == pytest.approx(0.05)  # max(0.05,0.05,0.05) + 0

    def test_all_components_stressed(self):
        # IVP=0.2 (low vitality), IEH=0.9 (high stress), IET=0.8 (high heat)
        # IEP = 0.40·0.2 + 0.35·0.1 + 0.25·0.2 = 0.08 + 0.035 + 0.05 = 0.165
        result = _score_row(0.2, 0.9, 0.8, 0.05, 0.05, 0.05, weights=_WEIGHTS)
        assert result["iep"] == pytest.approx(0.40 * 0.2 + 0.35 * 0.1 + 0.25 * 0.2)

    def test_all_nodata_returns_none_and_full_uncertainty(self):
        # Edge case: no data at all
        result = _score_row(None, None, None, None, None, None, weights=_WEIGHTS)
        assert result["iep"] is None
        assert result["uncertainty"] == pytest.approx(1.0)

    def test_only_ivp_available(self):
        # Weight redistributed: ivp gets 1.0
        # IEP = 0.75; uncertainty = max(0.05) + (0.35+0.25)×0.80 = 0.05 + 0.48 = 0.53
        result = _score_row(0.75, None, None, 0.05, None, None, weights=_WEIGHTS)
        assert result["iep"] == pytest.approx(0.75)
        assert result["uncertainty"] == pytest.approx(0.05 + 0.60 * 0.80)

    def test_only_ieh_available_and_inverted(self):
        # IEH=1.0 → fully stressed → 1−1.0 = 0.0 contribution to health
        # IEP = 0.0
        result = _score_row(None, 1.0, None, None, 0.00, None, weights=_WEIGHTS)
        assert result["iep"] == pytest.approx(0.0)

    def test_only_iet_available_inverted(self):
        # IET=0.0 → no thermal stress → 1−0.0 = 1.0 contribution → IEP=1.0
        result = _score_row(None, None, 0.0, None, None, 0.0, weights=_WEIGHTS)
        assert result["iep"] == pytest.approx(1.0)

    def test_two_components_available(self):
        # IVP and IEH available; IET missing (weight 0.25 redistributed)
        # new adj_w: ivp = 0.40/0.75 ≈ 0.5333, ieh = 0.35/0.75 ≈ 0.4667
        # health: ivp=0.7, ieh=1−0.3=0.7 → both 0.7 → IEP=0.7
        result = _score_row(0.7, 0.3, None, 0.05, 0.05, None, weights=_WEIGHTS)
        assert result["iep"] == pytest.approx(0.7)

    def test_max_uncertainty_propagates(self):
        # IVP has high uncertainty (0.80), IEH has low (0.05); IET missing
        # max_u = 0.80; missing_pen = 0.25×0.80 = 0.20 → total = 1.0 (clipped)
        result = _score_row(0.7, 0.3, None, 0.80, 0.05, None, weights=_WEIGHTS)
        assert result["uncertainty"] == pytest.approx(1.0)

    def test_iep_clipped_to_one(self):
        # All components at extreme healthy end
        result = _score_row(1.0, 0.0, 0.0, 0.0, 0.0, 0.0, weights=_WEIGHTS)
        assert result["iep"] == pytest.approx(1.0)

    def test_iep_clipped_to_zero(self):
        # All components at extreme stressed end
        result = _score_row(0.0, 1.0, 1.0, 0.0, 0.0, 0.0, weights=_WEIGHTS)
        assert result["iep"] == pytest.approx(0.0)


# ── _classify_status ───────────────────────────────────────────────────────────


class TestClassifyStatus:
    def test_good_at_threshold(self):
        assert _classify_status(0.70, _STATUS_THR) == "good"

    def test_good_above_threshold(self):
        assert _classify_status(0.90, _STATUS_THR) == "good"

    def test_watch_at_threshold(self):
        assert _classify_status(0.50, _STATUS_THR) == "watch"

    def test_watch_just_below_good(self):
        assert _classify_status(0.699, _STATUS_THR) == "watch"

    def test_concern_at_threshold(self):
        assert _classify_status(0.30, _STATUS_THR) == "concern"

    def test_concern_just_below_watch(self):
        assert _classify_status(0.499, _STATUS_THR) == "concern"

    def test_critical_below_concern(self):
        assert _classify_status(0.25, _STATUS_THR) == "critical"

    def test_critical_at_zero(self):
        assert _classify_status(0.0, _STATUS_THR) == "critical"

    def test_none_returns_unknown(self):
        assert _classify_status(None, _STATUS_THR) == "unknown"

    def test_nan_returns_unknown(self):
        assert _classify_status(float("nan"), _STATUS_THR) == "unknown"

    def test_inf_returns_unknown(self):
        assert _classify_status(float("inf"), _STATUS_THR) == "unknown"


# ── Edge-case integration: IEP formula consistency with fixture data ────────────


class TestIepFormulaConsistency:
    """
    Cross-checks the _score_row formula against the synthetic values defined in
    the indicator_parquet fixture (conftest.py).  Ensures the expected IEP values
    are derivable from first principles, so the fixture is self-documenting.
    """

    @pytest.mark.parametrize("uid, ivp, ieh, iet, expected_iep", [
        ("HRT-0001", 0.85, 0.15, 0.10, 0.40 * 0.85 + 0.35 * 0.85 + 0.25 * 0.90),
        ("HRT-0002", 0.55, 0.45, 0.40, 0.40 * 0.55 + 0.35 * 0.55 + 0.25 * 0.60),
        ("HRT-0003", 0.25, 0.75, 0.80, 0.40 * 0.25 + 0.35 * 0.25 + 0.25 * 0.20),
    ])
    def test_formula_matches_fixture(self, uid, ivp, ieh, iet, expected_iep):
        result = _score_row(ivp, ieh, iet, 0.05, 0.05, 0.05, weights=_WEIGHTS)
        assert result["iep"] == pytest.approx(expected_iep, abs=1e-6)

    def test_hrt_0001_is_good_status(self):
        # IEP ≈ 0.863 → good
        iep = 0.40 * 0.85 + 0.35 * 0.85 + 0.25 * 0.90
        assert _classify_status(iep, _STATUS_THR) == "good"

    def test_hrt_0002_is_watch_status(self):
        # IEP ≈ 0.563 → watch
        iep = 0.40 * 0.55 + 0.35 * 0.55 + 0.25 * 0.60
        assert _classify_status(iep, _STATUS_THR) == "watch"

    def test_hrt_0003_is_critical_status(self):
        # IEP ≈ 0.238 → critical
        iep = 0.40 * 0.25 + 0.35 * 0.25 + 0.25 * 0.20
        assert _classify_status(iep, _STATUS_THR) == "critical"
