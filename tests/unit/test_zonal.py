"""
Tests for palmeral.indicators.zonal.zonal_stats_from_cog.

Uses programmatically generated tiny GeoTIFF fixtures (from conftest.py) so
no raster files need to be committed.  All rasters are in EPSG:25830 matching
the analysis CRS; the function handles reprojection from other CRS automatically.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import numpy as np
import pytest
import rasterio
from rasterio.transform import from_bounds
from shapely.geometry import box

from palmeral.indicators.zonal import zonal_stats_from_cog

# Module-level constants from conftest (same bounding box)
_LEFT, _BOTTOM, _RIGHT, _TOP = 714_000.0, 4_234_000.0, 714_100.0, 4_234_100.0


# ── Basic correctness ──────────────────────────────────────────────────────────


class TestZonalStatsBasic:
    def test_returns_one_row_per_polygon(self, tiny_cog, huertos_gdf):
        result = zonal_stats_from_cog(tiny_cog, huertos_gdf)
        assert len(result) == len(huertos_gdf)

    def test_unit_ids_preserved(self, tiny_cog, huertos_gdf):
        result = zonal_stats_from_cog(tiny_cog, huertos_gdf)
        assert set(result["unit_id"]) == {"HRT-0001", "HRT-0002", "HRT-0003"}

    def test_has_expected_columns(self, tiny_cog, huertos_gdf):
        result = zonal_stats_from_cog(tiny_cog, huertos_gdf)
        expected = {"unit_id", "mean", "median", "std", "min", "max",
                    "n_valid_pixels", "n_total_pixels"}
        assert expected.issubset(result.columns)

    def test_valid_pixels_positive(self, tiny_cog, huertos_gdf):
        # Each polygon covers 4 rows (rows 0–3 are valid); should have >0 valid pixels
        result = zonal_stats_from_cog(tiny_cog, huertos_gdf)
        assert (result["n_valid_pixels"] > 0).all()

    def test_mean_within_raster_value_range(self, tiny_cog, huertos_gdf):
        # Raster values are 0.0–7.0; each huerto mean must be in [0, 7]
        result = zonal_stats_from_cog(tiny_cog, huertos_gdf)
        assert result["mean"].dropna().between(0.0, 7.0).all()

    def test_min_leq_mean_leq_max(self, tiny_cog, huertos_gdf):
        result = zonal_stats_from_cog(tiny_cog, huertos_gdf)
        valid = result.dropna(subset=["mean", "min", "max"])
        assert (valid["min"] <= valid["mean"] + 1e-6).all()
        assert (valid["mean"] <= valid["max"] + 1e-6).all()

    def test_n_total_pixels_geq_n_valid(self, tiny_cog, huertos_gdf):
        result = zonal_stats_from_cog(tiny_cog, huertos_gdf)
        assert (result["n_total_pixels"] >= result["n_valid_pixels"]).all()


# ── Nodata handling ────────────────────────────────────────────────────────────


class TestZonalStatsNodata:
    def test_all_nodata_polygon_gives_zero_valid_pixels(self, all_nodata_cog):
        # The all_nodata_cog fixture covers the same bounding box; all pixels are -9999
        poly = box(_LEFT, _BOTTOM, _RIGHT, _TOP)
        gdf = gpd.GeoDataFrame(
            {"huerto_id": ["HRT-NODATA"], "geometry": [poly]},
            crs="EPSG:25830",
        )
        result = zonal_stats_from_cog(all_nodata_cog, gdf)
        assert result.iloc[0]["n_valid_pixels"] == 0

    def test_all_nodata_polygon_mean_is_null(self, all_nodata_cog):
        poly = box(_LEFT, _BOTTOM, _RIGHT, _TOP)
        gdf = gpd.GeoDataFrame(
            {"huerto_id": ["HRT-NODATA"], "geometry": [poly]},
            crs="EPSG:25830",
        )
        result = zonal_stats_from_cog(all_nodata_cog, gdf)
        assert result.iloc[0]["mean"] is None or np.isnan(result.iloc[0]["mean"] or float("nan"))

    def test_tiny_cog_nodata_rows_reduce_valid_count(self, tiny_cog, huertos_gdf):
        # Raster is 8×8; rows 4–7 are nodata. Valid rows: 0–3 (4 rows per polygon column).
        result = zonal_stats_from_cog(tiny_cog, huertos_gdf)
        # n_total ≥ n_valid (some pixels are nodata rows)
        assert (result["n_total_pixels"] > result["n_valid_pixels"]).any()


# ── Error handling ─────────────────────────────────────────────────────────────


class TestZonalStatsErrors:
    def test_missing_cog_raises_file_not_found(self, huertos_gdf):
        with pytest.raises(FileNotFoundError, match="COG not found"):
            zonal_stats_from_cog(Path("/nonexistent/path.tif"), huertos_gdf)

    def test_missing_unit_id_column_raises_key_error(self, tiny_cog):
        gdf = gpd.GeoDataFrame(
            {"wrong_col": ["X"], "geometry": [box(_LEFT, _BOTTOM, _RIGHT, _TOP)]},
            crs="EPSG:25830",
        )
        with pytest.raises(KeyError, match="huerto_id"):
            zonal_stats_from_cog(tiny_cog, gdf)

    def test_custom_unit_id_col_works(self, tiny_cog):
        gdf = gpd.GeoDataFrame(
            {"my_id": ["UNIT-A"], "geometry": [box(_LEFT, _BOTTOM, _RIGHT, _TOP)]},
            crs="EPSG:25830",
        )
        result = zonal_stats_from_cog(tiny_cog, gdf, unit_id_col="my_id")
        assert result.iloc[0]["unit_id"] == "UNIT-A"


# ── CRS reprojection ───────────────────────────────────────────────────────────


class TestZonalStatsCrsReprojection:
    def test_polygons_in_4326_reprojected_automatically(self, tiny_cog, huertos_gdf):
        # Reproject the fixture GDF from EPSG:25830 to EPSG:4326
        gdf_4326 = huertos_gdf.to_crs("EPSG:4326")
        result = zonal_stats_from_cog(tiny_cog, gdf_4326)
        # Should succeed; all polygons should have >0 valid pixels after reprojection
        assert len(result) == 3
        assert (result["n_valid_pixels"] > 0).all()

    def test_output_shape_independent_of_input_crs(self, tiny_cog, huertos_gdf):
        result_25830 = zonal_stats_from_cog(tiny_cog, huertos_gdf)
        result_4326  = zonal_stats_from_cog(tiny_cog, huertos_gdf.to_crs("EPSG:4326"))
        assert len(result_25830) == len(result_4326)
        assert set(result_25830.columns) == set(result_4326.columns)


# ── all_touched parameter ──────────────────────────────────────────────────────


class TestZonalStatsAllTouched:
    def test_all_touched_gives_geq_pixels(self, tiny_cog, huertos_gdf):
        # all_touched=True always includes ≥ as many pixels as the default
        r_default = zonal_stats_from_cog(tiny_cog, huertos_gdf, all_touched=False)
        r_touched  = zonal_stats_from_cog(tiny_cog, huertos_gdf, all_touched=True)
        assert (r_touched["n_valid_pixels"] >= r_default["n_valid_pixels"]).all()
