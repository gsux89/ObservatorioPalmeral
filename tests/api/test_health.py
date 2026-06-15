"""
API tests for GET /health.

Uses the api_client fixture from conftest.py which provides a TestClient backed
by a temporary data root (no real indicator files on disk).
"""

from __future__ import annotations


class TestHealthEndpoint:
    def test_returns_200(self, api_client):
        resp = api_client.get("/health")
        assert resp.status_code == 200

    def test_response_has_required_fields(self, api_client):
        data = api_client.get("/health").json()
        assert "status" in data
        assert "api_version" in data
        assert "data_root" in data
        assert "indicators_index" in data

    def test_status_is_ok_or_degraded(self, api_client):
        data = api_client.get("/health").json()
        assert data["status"] in ("ok", "degraded")

    def test_empty_data_root_yields_empty_indicators_index(self, api_client):
        data = api_client.get("/health").json()
        idx = data["indicators_index"]
        # tmp_path has no parquet files → all lists should be empty
        for code in ("IVP", "IEH", "IET", "IEP"):
            assert idx.get(code, []) == []

    def test_latest_period_none_when_no_data(self, api_client):
        data = api_client.get("/health").json()
        assert data.get("latest_period") is None

    def test_api_version_is_string(self, api_client):
        data = api_client.get("/health").json()
        assert isinstance(data["api_version"], str)
        assert len(data["api_version"]) > 0

    def test_indicators_populated_when_parquets_exist(
        self, tmp_path, monkeypatch, indicator_parquet
    ):
        """With parquet files in place the health endpoint reports them."""
        from fastapi.testclient import TestClient
        from palmeral.api.app import create_app, get_settings

        # Point data_root at the tmp_path that holds the indicator_parquet fixture files
        # The indicator_parquet fixture uses its own tmp_path; we can't mix fixtures here.
        # Instead, create a minimal parquet in a fresh tmp dir linked to the API.
        import pandas as pd

        ind_dir = tmp_path / "data" / "outputs" / "indicators"
        ind_dir.mkdir(parents=True, exist_ok=True)
        row = {
            "unit_id": "HRT-0001", "period": "2024-06",
            "value": 0.75, "value_normalized": 0.75,
            "uncertainty": 0.05, "is_reliable": True,
            "indicator_code": "IVP",
        }
        pd.DataFrame([row]).to_parquet(
            ind_dir / "IVP_2024-06_huertos.parquet", index=False
        )

        monkeypatch.setenv("PALMERAL_DATA_ROOT", str(tmp_path))
        monkeypatch.setenv("PALMERAL_ADMIN_TOKEN", "test-token")
        get_settings.cache_clear()

        app = create_app()
        with TestClient(app) as client:
            data = client.get("/health").json()

        get_settings.cache_clear()

        assert "2024-06" in data["indicators_index"].get("IVP", [])
        assert data["latest_period"] is not None
