"""
API tests for the citizen-observation endpoints.

    POST   /api/observations
    GET    /api/observations
    GET    /api/observations/map-layer
    PATCH  /api/observations/{obs_id}  (admin-only)
    GET    /api/observations/{obs_id}

All tests use the api_client fixture (tmp data root, admin token = 'palmeral-test-token').
"""

from __future__ import annotations

import pytest

_VALID_PAYLOAD = {
    "lat": 38.2699,
    "lon": -0.7024,
    "category": "pest",
    "description": "Se observa Rhynchophorus ferrugineus en la base del tronco.",
}

_ADMIN_HEADERS = {"X-Admin-Token": "palmeral-test-token"}


# ── POST /api/observations ─────────────────────────────────────────────────────


class TestCreateObservation:
    def test_valid_payload_returns_201(self, api_client):
        resp = api_client.post("/api/observations", json=_VALID_PAYLOAD)
        assert resp.status_code == 201

    def test_created_observation_has_pending_status(self, api_client):
        resp = api_client.post("/api/observations", json=_VALID_PAYLOAD)
        assert resp.json()["status"] == "pending"

    def test_created_observation_has_uuid(self, api_client):
        resp = api_client.post("/api/observations", json=_VALID_PAYLOAD)
        obs_id = resp.json()["id"]
        assert len(obs_id) == 36  # UUID v4 string length

    def test_all_valid_categories_accepted(self, api_client):
        valid_cats = [
            "damage", "dead_palm", "drought_sign", "flooding",
            "healthy", "irrigation_issue", "other", "pest", "vandalism",
        ]
        for cat in valid_cats:
            payload = {**_VALID_PAYLOAD, "category": cat}
            resp = api_client.post("/api/observations", json=payload)
            assert resp.status_code == 201, f"Category '{cat}' was rejected unexpectedly"

    def test_invalid_category_returns_422(self, api_client):
        payload = {**_VALID_PAYLOAD, "category": "flying_saucer"}
        resp = api_client.post("/api/observations", json=payload)
        assert resp.status_code == 422

    def test_empty_description_returns_422(self, api_client):
        payload = {**_VALID_PAYLOAD, "description": ""}
        resp = api_client.post("/api/observations", json=payload)
        assert resp.status_code == 422

    def test_description_too_long_returns_422(self, api_client):
        payload = {**_VALID_PAYLOAD, "description": "x" * 2001}
        resp = api_client.post("/api/observations", json=payload)
        assert resp.status_code == 422

    def test_missing_lat_returns_422(self, api_client):
        payload = {k: v for k, v in _VALID_PAYLOAD.items() if k != "lat"}
        resp = api_client.post("/api/observations", json=payload)
        assert resp.status_code == 422

    def test_lat_out_of_range_returns_422(self, api_client):
        payload = {**_VALID_PAYLOAD, "lat": 91.0}
        resp = api_client.post("/api/observations", json=payload)
        assert resp.status_code == 422

    def test_photo_ref_optional(self, api_client):
        payload = {**_VALID_PAYLOAD, "photo_ref": "photo_2024_IMG_0042.jpg"}
        resp = api_client.post("/api/observations", json=payload)
        assert resp.status_code == 201
        assert resp.json()["photo_ref"] == "photo_2024_IMG_0042.jpg"

    def test_photo_ref_defaults_to_none(self, api_client):
        resp = api_client.post("/api/observations", json=_VALID_PAYLOAD)
        assert resp.json()["photo_ref"] is None

    def test_created_at_is_present(self, api_client):
        resp = api_client.post("/api/observations", json=_VALID_PAYLOAD)
        assert "created_at" in resp.json()
        assert resp.json()["created_at"] is not None


# ── GET /api/observations ──────────────────────────────────────────────────────


class TestListObservations:
    def test_empty_list_initially(self, api_client):
        resp = api_client.get("/api/observations")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 0
        assert data["items"] == []

    def test_created_observation_appears_in_list(self, api_client):
        api_client.post("/api/observations", json=_VALID_PAYLOAD)
        resp = api_client.get("/api/observations")
        assert resp.json()["total"] >= 1

    def test_pagination_fields_present(self, api_client):
        resp = api_client.get("/api/observations")
        data = resp.json()
        assert "total" in data
        assert "limit" in data
        assert "offset" in data
        assert "items" in data

    def test_filter_by_status(self, api_client):
        api_client.post("/api/observations", json=_VALID_PAYLOAD)
        resp = api_client.get("/api/observations?status=pending")
        assert resp.status_code == 200
        data = resp.json()
        assert all(item["status"] == "pending" for item in data["items"])

    def test_filter_by_invalid_status_returns_400(self, api_client):
        resp = api_client.get("/api/observations?status=flying_saucer")
        assert resp.status_code == 400

    def test_filter_by_category(self, api_client):
        api_client.post("/api/observations", json={**_VALID_PAYLOAD, "category": "healthy"})
        api_client.post("/api/observations", json={**_VALID_PAYLOAD, "category": "pest"})
        resp = api_client.get("/api/observations?category=healthy")
        data = resp.json()
        assert all(item["category"] == "healthy" for item in data["items"])

    def test_bbox_filter(self, api_client):
        api_client.post("/api/observations", json=_VALID_PAYLOAD)
        # Tight bbox that includes the observation point
        resp = api_client.get(
            "/api/observations?bbox=-0.71,38.26,-0.70,38.28"
        )
        assert resp.status_code == 200

    def test_bbox_malformed_returns_400(self, api_client):
        resp = api_client.get("/api/observations?bbox=not,valid")
        assert resp.status_code == 400

    def test_limit_respected(self, api_client):
        for _ in range(5):
            api_client.post("/api/observations", json=_VALID_PAYLOAD)
        resp = api_client.get("/api/observations?limit=2")
        assert len(resp.json()["items"]) <= 2


# ── GET /api/observations/{obs_id} ────────────────────────────────────────────


class TestGetObservation:
    def test_get_existing_observation(self, api_client):
        created = api_client.post("/api/observations", json=_VALID_PAYLOAD).json()
        resp = api_client.get(f"/api/observations/{created['id']}")
        assert resp.status_code == 200
        assert resp.json()["id"] == created["id"]

    def test_get_nonexistent_returns_404(self, api_client):
        resp = api_client.get("/api/observations/00000000-0000-0000-0000-000000000000")
        assert resp.status_code == 404

    def test_retrieved_fields_match_created(self, api_client):
        payload = {**_VALID_PAYLOAD, "category": "vandalism"}
        created = api_client.post("/api/observations", json=payload).json()
        retrieved = api_client.get(f"/api/observations/{created['id']}").json()
        assert retrieved["category"] == "vandalism"
        assert retrieved["lat"] == pytest.approx(payload["lat"])
        assert retrieved["lon"] == pytest.approx(payload["lon"])


# ── PATCH /api/observations/{obs_id} ─────────────────────────────────────────


class TestUpdateObservation:
    def _create(self, api_client) -> dict:
        return api_client.post("/api/observations", json=_VALID_PAYLOAD).json()

    def test_no_token_returns_401(self, api_client):
        obs = self._create(api_client)
        resp = api_client.patch(
            f"/api/observations/{obs['id']}",
            json={"status": "validated"},
        )
        assert resp.status_code == 401

    def test_wrong_token_returns_401(self, api_client):
        obs = self._create(api_client)
        resp = api_client.patch(
            f"/api/observations/{obs['id']}",
            json={"status": "validated"},
            headers={"X-Admin-Token": "wrong-secret"},
        )
        assert resp.status_code == 401

    def test_validate_pending_observation(self, api_client):
        obs = self._create(api_client)
        resp = api_client.patch(
            f"/api/observations/{obs['id']}",
            json={"status": "validated"},
            headers=_ADMIN_HEADERS,
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "validated"

    def test_reject_with_reason(self, api_client):
        obs = self._create(api_client)
        resp = api_client.patch(
            f"/api/observations/{obs['id']}",
            json={"status": "rejected", "rejection_reason": "Out of study area."},
            headers=_ADMIN_HEADERS,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "rejected"
        assert data["rejection_reason"] == "Out of study area."

    def test_reject_without_reason_returns_422(self, api_client):
        obs = self._create(api_client)
        resp = api_client.patch(
            f"/api/observations/{obs['id']}",
            json={"status": "rejected"},  # missing rejection_reason
            headers=_ADMIN_HEADERS,
        )
        assert resp.status_code == 422

    def test_link_to_huerto(self, api_client):
        obs = self._create(api_client)
        # pending → validated → linked
        api_client.patch(
            f"/api/observations/{obs['id']}",
            json={"status": "validated"},
            headers=_ADMIN_HEADERS,
        )
        resp = api_client.patch(
            f"/api/observations/{obs['id']}",
            json={"status": "linked", "huerto_id": "HRT-0042"},
            headers=_ADMIN_HEADERS,
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "linked"

    def test_invalid_status_transition_returns_422(self, api_client):
        # pending → linked (not allowed directly; must go via validated first)
        obs = self._create(api_client)
        resp = api_client.patch(
            f"/api/observations/{obs['id']}",
            json={"status": "linked"},
            headers=_ADMIN_HEADERS,
        )
        assert resp.status_code == 422

    def test_cannot_set_status_to_pending_directly(self, api_client):
        obs = self._create(api_client)
        resp = api_client.patch(
            f"/api/observations/{obs['id']}",
            # ObservationUpdate validator forbids 'pending' in status field
            json={"status": "pending"},
            headers=_ADMIN_HEADERS,
        )
        assert resp.status_code == 422

    def test_reopen_rejected_observation(self, api_client):
        obs = self._create(api_client)
        # pending → rejected
        api_client.patch(
            f"/api/observations/{obs['id']}",
            json={"status": "rejected", "rejection_reason": "Duplicate."},
            headers=_ADMIN_HEADERS,
        )
        # rejected → pending (re-open)
        resp = api_client.patch(
            f"/api/observations/{obs['id']}",
            json={"status": "pending"},
            headers=_ADMIN_HEADERS,
        )
        # ObservationUpdate rejects 'pending' at the schema level → 422
        assert resp.status_code == 422

    def test_reviewed_at_set_after_patch(self, api_client):
        obs = self._create(api_client)
        resp = api_client.patch(
            f"/api/observations/{obs['id']}",
            json={"status": "validated"},
            headers=_ADMIN_HEADERS,
        )
        assert resp.json()["reviewed_at"] is not None

    def test_patch_nonexistent_returns_404(self, api_client):
        resp = api_client.patch(
            "/api/observations/00000000-0000-0000-0000-000000000000",
            json={"status": "validated"},
            headers=_ADMIN_HEADERS,
        )
        assert resp.status_code == 404


# ── GET /api/observations/map-layer ──────────────────────────────────────────


class TestMapLayer:
    def test_returns_geojson_feature_collection(self, api_client):
        resp = api_client.get("/api/observations/map-layer")
        assert resp.status_code == 200
        data = resp.json()
        assert data["type"] == "FeatureCollection"
        assert "features" in data

    def test_pending_observation_not_in_map_layer(self, api_client):
        created = api_client.post("/api/observations", json=_VALID_PAYLOAD).json()
        resp = api_client.get("/api/observations/map-layer")
        ids_on_map = {f["properties"]["id"] for f in resp.json()["features"]}
        assert created["id"] not in ids_on_map

    def test_validated_observation_appears_on_map(self, api_client):
        created = api_client.post("/api/observations", json=_VALID_PAYLOAD).json()
        api_client.patch(
            f"/api/observations/{created['id']}",
            json={"status": "validated"},
            headers=_ADMIN_HEADERS,
        )
        resp = api_client.get("/api/observations/map-layer")
        ids_on_map = {f["properties"]["id"] for f in resp.json()["features"]}
        assert created["id"] in ids_on_map

    def test_linked_observation_appears_on_map(self, api_client):
        created = api_client.post("/api/observations", json=_VALID_PAYLOAD).json()
        obs_id = created["id"]
        api_client.patch(
            f"/api/observations/{obs_id}",
            json={"status": "validated"},
            headers=_ADMIN_HEADERS,
        )
        api_client.patch(
            f"/api/observations/{obs_id}",
            json={"status": "linked", "huerto_id": "HRT-0001"},
            headers=_ADMIN_HEADERS,
        )
        resp = api_client.get("/api/observations/map-layer")
        ids_on_map = {f["properties"]["id"] for f in resp.json()["features"]}
        assert obs_id in ids_on_map

    def test_rejected_observation_not_in_map_layer(self, api_client):
        created = api_client.post("/api/observations", json=_VALID_PAYLOAD).json()
        api_client.patch(
            f"/api/observations/{created['id']}",
            json={"status": "rejected", "rejection_reason": "Spam."},
            headers=_ADMIN_HEADERS,
        )
        resp = api_client.get("/api/observations/map-layer")
        ids_on_map = {f["properties"]["id"] for f in resp.json()["features"]}
        assert created["id"] not in ids_on_map

    def test_feature_geometry_is_point(self, api_client):
        created = api_client.post("/api/observations", json=_VALID_PAYLOAD).json()
        api_client.patch(
            f"/api/observations/{created['id']}",
            json={"status": "validated"},
            headers=_ADMIN_HEADERS,
        )
        resp = api_client.get("/api/observations/map-layer")
        for feature in resp.json()["features"]:
            assert feature["geometry"]["type"] == "Point"
            coords = feature["geometry"]["coordinates"]
            assert len(coords) == 2  # [lon, lat]
