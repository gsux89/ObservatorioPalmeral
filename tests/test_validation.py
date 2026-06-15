"""
Tests for palmeral.utils.validation — the cross-pipeline validation layer.

Covers CRS assertion, geometry validity checking, indicator schema conformance,
and the missing-data report generator.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import Polygon, box

from palmeral.utils.validation import (
    ANALYSIS_CRS,
    OUTPUT_CRS,
    assert_crs,
    check_geometry_validity,
    missing_data_report,
    validate_indicator_schema,
)


# ── CRS constants ──────────────────────────────────────────────────────────────


def test_analysis_crs_constant():
    assert ANALYSIS_CRS == "EPSG:25830"


def test_output_crs_constant():
    assert OUTPUT_CRS == "EPSG:4326"


# ── assert_crs ─────────────────────────────────────────────────────────────────


class TestAssertCrs:
    def test_correct_crs_passes(self, huertos_gdf):
        assert_crs(huertos_gdf, expected="EPSG:25830")  # must not raise

    def test_wrong_crs_raises(self, huertos_gdf):
        with pytest.raises(ValueError, match="CRS mismatch"):
            assert_crs(huertos_gdf, expected="EPSG:4326")

    def test_reprojected_gdf_passes(self, huertos_gdf):
        gdf_4326 = huertos_gdf.to_crs("EPSG:4326")
        assert_crs(gdf_4326, expected="EPSG:4326")

    def test_default_expected_is_analysis_crs(self, huertos_gdf):
        # Default is EPSG:25830, same as the fixture
        assert_crs(huertos_gdf)  # must not raise

    def test_raster_path_correct_crs(self, tiny_cog):
        assert_crs(tiny_cog, expected="EPSG:25830")

    def test_raster_path_wrong_crs(self, tiny_cog):
        with pytest.raises(ValueError, match="CRS mismatch"):
            assert_crs(tiny_cog, expected="EPSG:4326")

    def test_geojson_path(self, fixtures_dir):
        gj_path = fixtures_dir / "huertos_3.geojson"
        # GeoJSON is in EPSG:4326 (RFC 7946)
        assert_crs(gj_path, expected="EPSG:4326")

    def test_undefined_crs_raises(self):
        gdf = gpd.GeoDataFrame({"geometry": [box(0, 0, 1, 1)]})
        # No CRS set
        with pytest.raises(ValueError, match="CRS is undefined"):
            assert_crs(gdf, expected="EPSG:25830")

    def test_name_label_in_error_message(self, huertos_gdf):
        with pytest.raises(ValueError, match="my_layer"):
            assert_crs(huertos_gdf, expected="EPSG:4326", name="my_layer")

    def test_unsupported_file_type_raises(self, tmp_path):
        dummy = tmp_path / "file.csv"
        dummy.write_text("a,b\n1,2")
        with pytest.raises(ValueError, match="Unsupported file type"):
            assert_crs(dummy, expected="EPSG:25830")

    def test_invalid_expected_string_raises(self, huertos_gdf):
        with pytest.raises(ValueError, match="EPSG:NNNNN"):
            assert_crs(huertos_gdf, expected="25830")


# ── check_geometry_validity ────────────────────────────────────────────────────


class TestCheckGeometryValidity:
    def test_all_valid_returns_empty_list(self, huertos_gdf):
        assert check_geometry_validity(huertos_gdf) == []

    def test_none_geometry_flagged(self):
        gdf = gpd.GeoDataFrame(
            {"huerto_id": ["NULL-01"], "geometry": [None]},
            crs="EPSG:25830",
        )
        assert "NULL-01" in check_geometry_validity(gdf)

    def test_empty_polygon_flagged(self):
        gdf = gpd.GeoDataFrame(
            {"huerto_id": ["EMPTY-01"], "geometry": [Polygon()]},
            crs="EPSG:25830",
        )
        assert "EMPTY-01" in check_geometry_validity(gdf)

    def test_self_intersecting_polygon_flagged(self):
        # Bowtie / figure-8 polygon — Shapely reports this as invalid
        bowtie = Polygon([(0, 0), (2, 2), (2, 0), (0, 2)])
        gdf = gpd.GeoDataFrame(
            {"huerto_id": ["BOWTIE-01"], "geometry": [bowtie]},
            crs="EPSG:25830",
        )
        invalids = check_geometry_validity(gdf)
        assert "BOWTIE-01" in invalids

    def test_mixed_valid_and_invalid(self, huertos_gdf):
        bad = gpd.GeoDataFrame(
            {"huerto_id": ["BAD"], "geometry": [None]},
            crs="EPSG:25830",
        )
        mixed = gpd.GeoDataFrame(
            pd.concat([huertos_gdf, bad], ignore_index=True),
            crs="EPSG:25830",
        )
        invalids = check_geometry_validity(mixed)
        assert invalids == ["BAD"]

    def test_falls_back_to_row_index_without_id_col(self):
        gdf = gpd.GeoDataFrame({"geometry": [None]}, crs="EPSG:25830")
        invalids = check_geometry_validity(gdf)
        assert len(invalids) == 1  # row index 0 reported as string

    def test_uses_unit_id_col_as_fallback(self):
        gdf = gpd.GeoDataFrame(
            {"unit_id": ["U-001"], "geometry": [None]},
            crs="EPSG:25830",
        )
        assert "U-001" in check_geometry_validity(gdf)


# ── validate_indicator_schema ──────────────────────────────────────────────────


class TestValidateIndicatorSchema:
    def _good_row(self, code: str = "IVP") -> dict:
        row = {
            "unit_id": "HRT-0001", "period": "2024-06",
            "value": 0.75, "value_normalized": 0.75,
            "uncertainty": 0.10, "is_reliable": True,
        }
        if code == "IEP":
            row["status"] = "good"
        return row

    def test_valid_ivp_schema_no_errors(self):
        df = pd.DataFrame([self._good_row("IVP")])
        assert validate_indicator_schema(df, "IVP") == []

    def test_valid_iep_schema_no_errors(self):
        df = pd.DataFrame([self._good_row("IEP")])
        assert validate_indicator_schema(df, "IEP") == []

    def test_missing_required_column_reported(self):
        df = pd.DataFrame([{"unit_id": "HRT-0001", "period": "2024-06"}])
        errors = validate_indicator_schema(df, "IVP")
        assert any("Missing required columns" in e for e in errors)
        # Should mention at least one of the missing columns
        assert any("value" in e or "uncertainty" in e for e in errors)

    def test_iep_missing_status_column(self):
        row = self._good_row("IEP")
        del row["status"]
        df = pd.DataFrame([row])
        errors = validate_indicator_schema(df, "IEP")
        assert any("status" in e for e in errors)

    def test_wrong_period_format_reported(self):
        row = self._good_row()
        row["period"] = "2024/06"  # slash instead of dash
        df = pd.DataFrame([row])
        errors = validate_indicator_schema(df, "IVP")
        assert any("period" in e.lower() for e in errors)

    def test_unknown_code_returns_error(self):
        errors = validate_indicator_schema(pd.DataFrame(), "XYZ")
        assert any("Unknown indicator code" in e for e in errors)

    def test_strict_value_out_of_range_reported(self):
        row = self._good_row()
        row["value"] = 1.5  # exceeds [0, 1]
        df = pd.DataFrame([row])
        errors = validate_indicator_schema(df, "IVP", strict=True)
        assert any("value" in e and "[0, 1]" in e for e in errors)

    def test_strict_valid_range_no_errors(self):
        df = pd.DataFrame([self._good_row()])
        assert validate_indicator_schema(df, "IVP", strict=True) == []

    def test_strict_invalid_iep_status(self):
        row = self._good_row("IEP")
        row["status"] = "excellent"  # not a valid status
        df = pd.DataFrame([row])
        errors = validate_indicator_schema(df, "IEP", strict=True)
        assert any("status" in e.lower() for e in errors)

    def test_strict_valid_iep_statuses_accepted(self):
        for status in ("good", "watch", "concern", "critical", "unknown"):
            row = self._good_row("IEP")
            row["status"] = status
            df = pd.DataFrame([row])
            errors = validate_indicator_schema(df, "IEP", strict=True)
            assert errors == [], f"Status '{status}' should be valid but got: {errors}"

    def test_case_insensitive_code_normalisation(self):
        df = pd.DataFrame([self._good_row()])
        # Passing lowercase should be normalised to uppercase
        assert validate_indicator_schema(df, "ivp") == []

    def test_fixture_data_passes_validation(self, indicator_parquet):
        ind_dir = indicator_parquet["indicators_dir"]
        for code in ("IVP", "IEH", "IET", "IEP"):
            df = pd.read_parquet(ind_dir / f"{code}_2024-01_huertos.parquet")
            errors = validate_indicator_schema(df, code, strict=True)
            assert errors == [], f"{code}: {errors}"


# ── missing_data_report ────────────────────────────────────────────────────────


class TestMissingDataReport:
    def test_empty_directory_all_missing(self, tmp_path):
        ind_dir = tmp_path / "indicators"
        ind_dir.mkdir()
        report = missing_data_report(ind_dir, expected_periods=["2024-01"])
        assert len(report["missing_files"]) == 4  # four codes × one period
        assert report["available_files"] == []

    def test_nonexistent_directory_all_missing(self, tmp_path):
        ind_dir = tmp_path / "does_not_exist"
        report = missing_data_report(ind_dir, expected_periods=["2024-01"])
        assert len(report["missing_files"]) == 4

    def test_full_coverage_no_missing(self, indicator_parquet):
        ind_dir = indicator_parquet["indicators_dir"]
        periods  = indicator_parquet["periods"]
        report = missing_data_report(ind_dir, expected_periods=periods)
        assert report["missing_files"] == []
        assert len(report["available_files"]) == 4 * len(periods)

    def test_partial_coverage_detected(self, tmp_path):
        ind_dir = tmp_path / "indicators"
        ind_dir.mkdir()
        # Only write IVP for 2024-01
        pd.DataFrame(
            [{"unit_id": "HRT-0001", "period": "2024-01", "value": 0.5}]
        ).to_parquet(ind_dir / "IVP_2024-01_huertos.parquet", index=False)

        report = missing_data_report(
            ind_dir, codes=["IVP", "IEH"], expected_periods=["2024-01"]
        )
        assert {"code": "IVP", "period": "2024-01"} in report["available_files"]
        assert {"code": "IEH", "period": "2024-01"} in report["missing_files"]

    def test_missing_unit_detection(self, indicator_parquet):
        ind_dir = indicator_parquet["indicators_dir"]
        periods  = indicator_parquet["periods"]
        report = missing_data_report(
            ind_dir,
            expected_periods=periods,
            expected_units=["HRT-0001", "HRT-9999"],  # HRT-9999 does not exist
        )
        missing_uids = {r["unit_id"] for r in report["missing_units"]}
        assert "HRT-9999" in missing_uids
        assert "HRT-0001" not in missing_uids

    def test_all_units_present_no_missing_units(self, indicator_parquet):
        ind_dir = indicator_parquet["indicators_dir"]
        periods  = indicator_parquet["periods"]
        unit_ids = indicator_parquet["unit_ids"]
        report = missing_data_report(
            ind_dir,
            expected_periods=periods,
            expected_units=unit_ids,
        )
        assert report["missing_units"] == []

    def test_codes_filter_restricts_check(self, indicator_parquet):
        ind_dir = indicator_parquet["indicators_dir"]
        periods  = indicator_parquet["periods"]
        report = missing_data_report(
            ind_dir, codes=["IVP"], expected_periods=periods
        )
        codes_in_report = {r["code"] for r in report["available_files"]}
        assert codes_in_report == {"IVP"}

    def test_no_expected_periods_uses_on_disk(self, indicator_parquet):
        ind_dir  = indicator_parquet["indicators_dir"]
        report = missing_data_report(ind_dir)
        # Both 2024-01 and 2024-02 exist on disk; no missing files expected
        assert report["missing_files"] == []
        assert len(report["available_files"]) == 4 * 2  # 4 codes × 2 periods
