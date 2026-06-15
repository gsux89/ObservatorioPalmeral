"""
Shared pytest fixtures for the Palmeral test suite.

Rasters and DataFrames are generated programmatically at test time from known
values — no large binary assets are committed.  All spatial fixtures are anchored
to the Palmeral de Elche area:

    Analysis CRS : EPSG:25830  (UTM zone 30N — used by raster pipeline)
    Delivery CRS : EPSG:4326   (used by API and web frontend)
    Bounding box : 714 000–714 100 E, 4 234 000–4 234 100 N  (EPSG:25830)
                   ≈ 100 m × 100 m near the Palmeral.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
import rasterio
from rasterio.transform import from_bounds
from shapely.geometry import box

# ── Bounding box (EPSG:25830) ──────────────────────────────────────────────────

_LEFT   = 714_000.0
_BOTTOM = 4_234_000.0
_RIGHT  = _LEFT   + 100.0
_TOP    = _BOTTOM + 100.0


# ── Vector fixtures ────────────────────────────────────────────────────────────


def _make_huertos_gdf() -> gpd.GeoDataFrame:
    """Three 33 m-wide rectangular polygons in EPSG:25830 (mock huertos)."""
    w = (_RIGHT - _LEFT) / 3
    polys = [
        box(_LEFT + i * w, _BOTTOM, _LEFT + (i + 1) * w, _TOP)
        for i in range(3)
    ]
    return gpd.GeoDataFrame(
        {"huerto_id": ["HRT-0001", "HRT-0002", "HRT-0003"], "geometry": polys},
        crs="EPSG:25830",
    )


@pytest.fixture(scope="session")
def huertos_gdf() -> gpd.GeoDataFrame:
    """Three-huerto GeoDataFrame in EPSG:25830 (session-scoped, read-only)."""
    return _make_huertos_gdf()


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    """Path to tests/fixtures/ directory with committed spatial files."""
    return Path(__file__).parent / "fixtures"


# ── Raster fixtures ────────────────────────────────────────────────────────────


@pytest.fixture
def tiny_cog(tmp_path: Path) -> Path:
    """
    8×8 float32 GeoTIFF in EPSG:25830, nodata = -9999.

    Pixel layout:
        Rows 0–3  : valid — pixel value = column index (0.0 … 7.0).
        Rows 4–7  : nodata (-9999).

    Known statistics for HRT-0001 (cols 0–2, rows 0–3):
        mean ≈ 1.0, n_valid_pixels = 12.
    """
    nrows, ncols = 8, 8
    valid_half = np.tile(np.arange(ncols, dtype=np.float32), (nrows // 2, 1))
    nodata_half = np.full((nrows // 2, ncols), -9_999.0, dtype=np.float32)
    data = np.vstack([valid_half, nodata_half])

    cog_path = tmp_path / "tiny.tif"
    transform = from_bounds(_LEFT, _BOTTOM, _RIGHT, _TOP, ncols, nrows)
    with rasterio.open(
        cog_path, "w", driver="GTiff",
        height=nrows, width=ncols, count=1,
        dtype="float32", crs="EPSG:25830",
        transform=transform, nodata=-9_999.0,
    ) as dst:
        dst.write(data, 1)

    return cog_path


@pytest.fixture
def all_nodata_cog(tmp_path: Path) -> Path:
    """4×4 GeoTIFF where every pixel is nodata — used to test empty-polygon edge case."""
    cog_path = tmp_path / "nodata.tif"
    data = np.full((4, 4), -9_999.0, dtype=np.float32)
    transform = from_bounds(_LEFT, _BOTTOM, _RIGHT, _TOP, 4, 4)
    with rasterio.open(
        cog_path, "w", driver="GTiff",
        height=4, width=4, count=1,
        dtype="float32", crs="EPSG:25830",
        transform=transform, nodata=-9_999.0,
    ) as dst:
        dst.write(data, 1)
    return cog_path


# ── Parquet fixtures ───────────────────────────────────────────────────────────


@pytest.fixture
def indicator_parquet(tmp_path: Path) -> dict:
    """
    Write synthetic IVP / IEH / IET / IEP parquet files for two periods.

    Three huertos with known values:
        HRT-0001 : high IVP, low IEH, low IET  → IEP ≈ 0.863 (good)
        HRT-0002 : mid   IVP, mid IEH, mid IET → IEP ≈ 0.563 (watch)
        HRT-0003 : low   IVP, high IEH, high IET → IEP ≈ 0.238 (critical)

    IEP formula: 0.40·IVP + 0.35·(1−IEH) + 0.25·(1−IET)
    """
    ind_dir = tmp_path / "data" / "outputs" / "indicators"
    ind_dir.mkdir(parents=True)

    periods = ["2024-01", "2024-02"]

    _ivp = {"HRT-0001": 0.85, "HRT-0002": 0.55, "HRT-0003": 0.25}
    _ieh = {"HRT-0001": 0.15, "HRT-0002": 0.45, "HRT-0003": 0.75}
    _iet = {"HRT-0001": 0.10, "HRT-0002": 0.40, "HRT-0003": 0.80}
    _u   = {"HRT-0001": 0.05, "HRT-0002": 0.10, "HRT-0003": 0.15}

    for code, vals in [("IVP", _ivp), ("IEH", _ieh), ("IET", _iet)]:
        for period in periods:
            rows = [
                {
                    "unit_id": uid, "period": period, "indicator_code": code,
                    "value": v, "value_normalized": v,
                    "uncertainty": _u[uid], "is_reliable": True,
                    "n_valid_pixels": 12,
                }
                for uid, v in vals.items()
            ]
            pd.DataFrame(rows).to_parquet(
                ind_dir / f"{code}_{period}_huertos.parquet", index=False
            )

    # IEP: 0.40·IVP + 0.35·(1−IEH) + 0.25·(1−IET)
    _iep_vals = {
        uid: 0.40 * _ivp[uid] + 0.35 * (1 - _ieh[uid]) + 0.25 * (1 - _iet[uid])
        for uid in _ivp
    }
    _iep_status = {
        "HRT-0001": "good",
        "HRT-0002": "watch",
        "HRT-0003": "critical",
    }
    for period in periods:
        rows = [
            {
                "unit_id": uid, "period": period, "indicator_code": "IEP",
                "value": round(v, 4), "value_normalized": round(v, 4),
                "uncertainty": _u[uid], "is_reliable": True,
                "status": _iep_status[uid],
            }
            for uid, v in _iep_vals.items()
        ]
        pd.DataFrame(rows).to_parquet(
            ind_dir / f"IEP_{period}_huertos.parquet", index=False
        )

    return {
        "indicators_dir": ind_dir,
        "periods": periods,
        "unit_ids": list(_ivp.keys()),
        "iep_vals": _iep_vals,
    }


# ── API test client ────────────────────────────────────────────────────────────


@pytest.fixture
def api_client(tmp_path: Path, monkeypatch):
    """
    FastAPI TestClient backed by a temporary data root.

    Sets PALMERAL_DATA_ROOT to tmp_path and PALMERAL_ADMIN_TOKEN to a known
    test secret.  Clears the get_settings LRU cache before and after so that
    test-specific settings do not bleed across tests.
    """
    from fastapi.testclient import TestClient

    monkeypatch.setenv("PALMERAL_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("PALMERAL_ADMIN_TOKEN", "palmeral-test-token")

    from palmeral.api.app import create_app, get_settings

    get_settings.cache_clear()
    app = create_app()

    with TestClient(app) as client:
        yield client

    get_settings.cache_clear()
