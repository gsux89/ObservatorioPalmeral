"""
palmeral.api.schemas
====================
Pydantic v2 response schemas for the Observatorio del Palmeral read-only API.

These are *API* schemas — what external consumers see — and are deliberately
narrower than the pipeline's internal ``palmeral.schemas``.  They:

*  expose only fields useful to the web frontend and integrators
*  convert pipeline internals (NaN, enums) to clean JSON-serialisable types
*  are versioned independently of the pipeline schemas

All schemas use ``model_config = ConfigDict(from_attributes=True)`` so they
can be populated from ORM-style objects as well as plain dicts.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


# ── Application settings ──────────────────────────────────────────────────────


class Settings(BaseSettings):
    """
    Runtime configuration for the API.

    All fields can be overridden with environment variables prefixed
    ``PALMERAL_`` (e.g. ``PALMERAL_PORT=9000``).
    """

    host: str = Field("0.0.0.0", description="Bind address for uvicorn.")
    port: int = Field(8000, description="Listen port for uvicorn.")
    admin_token: str = Field(
        default="",
        description=(
            "Shared secret for the admin PATCH /api/observations/{id} endpoint.  "
            "Set via PALMERAL_ADMIN_TOKEN env var.  "
            "Must be a long random string in production.  "
            "TODO: Replace this shared-secret stub with JWT / OAuth2 before production."
        ),
    )
    data_root: Path = Field(
        default_factory=lambda: Path(__file__).resolve().parents[2],
        description="Absolute path to the project root (contains data/, config/).",
    )
    cors_allow_origins: list[str] = Field(
        default=["*"],
        description=(
            "List of allowed CORS origins.  Use ['*'] in development; "
            "restrict to the frontend domain in production."
        ),
    )
    api_version: str = "0.1.0"

    model_config = SettingsConfigDict(env_prefix="PALMERAL_", case_sensitive=False)

    # ── Derived paths (not settable via env) ─────────────────────────────────

    @property
    def outputs_dir(self) -> Path:
        return self.data_root / "data" / "outputs"

    @property
    def indicators_dir(self) -> Path:
        return self.outputs_dir / "indicators"

    @property
    def alerts_dir(self) -> Path:
        return self.outputs_dir / "alerts"

    @property
    def geojson_dir(self) -> Path:
        return self.outputs_dir / "geojson"

    @property
    def processed_dir(self) -> Path:
        return self.data_root / "data" / "processed"

    @property
    def catalogue_path(self) -> Path:
        return self.data_root / "data" / "catalogue.yaml"

    @property
    def config_path(self) -> Path:
        return self.data_root / "config" / "config.yaml"

    @property
    def obs_db_path(self) -> Path:
        return self.outputs_dir / "observations" / "observations.db"


# ── Indicator response schemas ────────────────────────────────────────────────


class IndicatorRecordOut(BaseModel):
    """
    One indicator observation for one spatial unit in one month.

    ``components`` carries indicator-specific scores for audit/display
    (e.g. ``ivp``, ``ieh``, ``iet`` for an IEP record; ``s_ndvi_level``,
    ``s_ndmi`` for an IVP record).  Keys vary by ``indicator_code``.
    """

    model_config = ConfigDict(from_attributes=True)

    unit_id: str = Field(..., description="Huerto or grid-cell identifier.")
    unit_type: str = Field("huerto", description="'huerto' or 'grid'.")
    indicator_code: str = Field(..., description="IVP | IEH | IET | IEP.")
    period: str = Field(..., description="Reference month YYYY-MM.")
    value: float | None = Field(
        None,
        ge=0.0,
        le=1.0,
        description="Composite score in [0, 1].  None when all inputs were missing.",
    )
    value_normalized: float | None = Field(None, ge=0.0, le=1.0)
    uncertainty: float | None = Field(
        None,
        ge=0.0,
        le=1.0,
        description="Quality penalty [0, 1]. 0 = fully reliable, 1 = unusable.",
    )
    is_reliable: bool | None = Field(
        None,
        description="True when uncertainty < 0.40 and value is not None.",
    )
    status: str | None = Field(
        None,
        description="IEP status class: 'good' | 'watch' | 'concern' | 'critical'. "
                    "Only populated for IEP records.",
    )
    computed_at: str | None = Field(None, description="UTC ISO-8601 timestamp.")
    components: dict[str, Any] = Field(
        default_factory=dict,
        description="Component scores and raw values for this record (audit trail).",
    )


class IndicatorListResponse(BaseModel):
    """Paginated list of indicator records matching the query filters."""

    total: int = Field(..., description="Total records matching the filters (before pagination).")
    limit: int
    offset: int
    items: list[IndicatorRecordOut]
    filters_applied: dict[str, Any] = Field(
        default_factory=dict,
        description="Echo of query parameters actually used.",
    )


class UnitHistoryResponse(BaseModel):
    """All available indicator records for one spatial unit, across all months and codes."""

    unit_id: str
    records: list[IndicatorRecordOut]
    periods_available: list[str] = Field(
        description="Sorted list of all YYYY-MM periods that have at least one record."
    )
    codes_available: list[str] = Field(
        description="Indicator codes found for this unit."
    )


# ── Layer catalogue schemas ───────────────────────────────────────────────────


class LayerSummary(BaseModel):
    """Summary of one map layer as returned by GET /api/layers."""

    id: str = Field(..., description="Stable kebab-case identifier.")
    title: str
    description: str = ""
    type: Literal["geojson", "cog", "parquet", "unknown"] = "unknown"
    indicator_codes: list[str] = Field(
        default_factory=list,
        description="Which composite indicators this layer feeds into.",
    )
    period: str | None = Field(
        None,
        description="For single-period layers: the reference month YYYY-MM.",
    )
    period_range: dict[str, str] | None = Field(
        None,
        description="For multi-period layers: {'first': 'YYYY-MM', 'last': 'YYYY-MM'}.",
    )
    available: bool = Field(
        ...,
        description="True when at least one file matching the path pattern exists on disk.",
    )
    path_hint: str | None = Field(
        None,
        description="Relative file path (or pattern) within the project root.",
    )
    source: str | None = None
    cadence: str | None = None
    license: str | None = None


class CogMetadata(BaseModel):
    """
    Raster COG metadata — returned for COG-type layers.

    Actual tile serving will be handled by TiTiler once deployed;
    ``tile_url_template`` documents the expected URL scheme.
    """

    path: str = Field(..., description="Relative path from project root.")
    crs: str = Field(..., description="Coordinate reference system as EPSG code string.")
    bbox_4326: list[float] = Field(
        ...,
        description="Bounding box [west, south, east, north] in EPSG:4326.",
    )
    width: int
    height: int
    n_bands: int
    dtype: str
    nodata: float | None = None
    tile_url_template: str = Field(
        default="TODO",
        description=(
            "TODO: when TiTiler is deployed, tiles will be available at "
            "/tiler/cog/tiles/{z}/{x}/{y}?url={encoded_cog_path}. "
            "See https://developmentseed.org/titiler/ for setup."
        ),
    )


class LayerDetailVector(BaseModel):
    """Full detail for a vector (GeoJSON) layer."""

    id: str
    title: str
    type: Literal["geojson"] = "geojson"
    period: str | None = None
    feature_count: int
    crs: str = "EPSG:4326"
    geojson: dict = Field(..., description="GeoJSON FeatureCollection.")


class LayerDetailCog(BaseModel):
    """Full detail for a raster (COG) layer — pixel data not returned."""

    id: str
    title: str
    type: Literal["cog"] = "cog"
    period: str | None = None
    metadata: CogMetadata


# ── Health / meta schema ──────────────────────────────────────────────────────


class HealthResponse(BaseModel):
    """API health and data-freshness summary."""

    status: Literal["ok", "degraded"] = "ok"
    api_version: str
    data_root: str = Field(..., description="Absolute path to the project data root.")
    indicators_index: dict[str, list[str]] = Field(
        ...,
        description=(
            "Available indicator Parquet files keyed by code: "
            "{'IVP': ['2024-01', ...], 'IEH': [...], ...}"
        ),
    )
    latest_period: str | None = Field(
        None,
        description="Most recent YYYY-MM across all indicator codes.",
    )
    total_units_latest: int | None = Field(
        None,
        description="Number of spatial units in the most recent IEP output.",
    )
    alerts_latest_period: str | None = Field(
        None,
        description="Most recent YYYY-MM in the alerts outputs directory.",
    )


# ── Time-series schemas ───────────────────────────────────────────────────────


class TimeSeriesPoint(BaseModel):
    """One monthly data point in a time series."""

    model_config = ConfigDict(from_attributes=True)

    period: str = Field(..., description="Reference month YYYY-MM.")
    value: float | None = Field(
        None,
        description="Composite score in [0, 1].  None when all inputs were missing.",
    )
    value_normalized: float | None = Field(None, ge=0.0, le=1.0)
    uncertainty: float | None = Field(
        None,
        ge=0.0,
        le=1.0,
        description="Data-quality penalty [0, 1].  0 = fully reliable.",
    )
    is_reliable: bool | None = Field(
        None,
        description="True when uncertainty < 0.40 and value is not None.",
    )


class TimeSeriesResponse(BaseModel):
    """
    Ordered monthly time series for one spatial unit and one indicator code.

    Points are sorted by ``period`` ascending and cover the requested date
    range (or all available periods when no range is specified).
    """

    unit_id: str
    indicator_code: str
    points: list[TimeSeriesPoint]
    periods_count: int = Field(..., description="Number of periods returned.")
    start: str | None = Field(None, description="Earliest period in the result (YYYY-MM).")
    end: str | None = Field(None, description="Latest period in the result (YYYY-MM).")


# ── Citizen observation schemas ───────────────────────────────────────────────

_VALID_OBS_CATEGORIES = frozenset(
    {
        "damage", "dead_palm", "drought_sign", "flooding", "healthy",
        "irrigation_issue", "other", "pest", "vandalism",
    }
)

_VALID_OBS_STATUSES = frozenset({"linked", "pending", "rejected", "validated"})


class ObservationCreate(BaseModel):
    """
    Request body for ``POST /api/observations``.

    Photo handling
    --------------
    ``photo_ref`` accepts a filename or object-storage key for a photo the
    client has already uploaded through a separate channel.  Native
    multipart/form-data photo upload is planned for v2; see
    ``palmeral/api/observations.py`` for the full roadmap.
    """

    lat: float = Field(
        ...,
        ge=-90.0,
        le=90.0,
        description="Latitude in WGS 84 (EPSG:4326).  Typically captured from device GPS.",
    )
    lon: float = Field(
        ...,
        ge=-180.0,
        le=180.0,
        description="Longitude in WGS 84 (EPSG:4326).",
    )
    category: str = Field(
        ...,
        description=(
            "damage | dead_palm | drought_sign | flooding | healthy | "
            "irrigation_issue | other | pest | vandalism"
        ),
    )
    description: str = Field(
        ...,
        min_length=1,
        max_length=2000,
        description="Free-text observer note (max 2 000 characters).",
    )
    photo_ref: str | None = Field(
        default=None,
        description=(
            "Filename or object-storage key of an already-uploaded photo.  "
            "v2 will add a dedicated ``POST /api/observations/{id}/photo`` endpoint."
        ),
    )

    @field_validator("category")
    @classmethod
    def _validate_category(cls, v: str) -> str:
        if v not in _VALID_OBS_CATEGORIES:
            raise ValueError(
                f"category must be one of {sorted(_VALID_OBS_CATEGORIES)}, got '{v}'"
            )
        return v


class ObservationOut(BaseModel):
    """API response for one citizen observation."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    lat: float
    lon: float
    huerto_id: str | None = None
    category: str
    description: str
    photo_ref: str | None = None
    status: str = Field(..., description="pending | validated | rejected | linked")
    rejection_reason: str | None = None
    created_at: str = Field(..., description="UTC ISO-8601 timestamp.")
    reviewed_at: str | None = None

    @classmethod
    def from_db(cls, obs: Any) -> "ObservationOut":
        """Convert an ObservationDB row to an API response model."""
        return cls(
            id=obs.id,
            lat=obs.lat,
            lon=obs.lon,
            huerto_id=obs.huerto_id,
            category=obs.category,
            description=obs.description,
            photo_ref=obs.photo_ref,
            status=obs.status,
            rejection_reason=obs.rejection_reason,
            created_at=obs.created_at.isoformat() if obs.created_at else "",
            reviewed_at=obs.reviewed_at.isoformat() if obs.reviewed_at else None,
        )


class ObservationUpdate(BaseModel):
    """
    Request body for PATCH /api/observations/{id} (admin-only).

    All fields are optional; only the provided fields are written.

    Status transitions allowed:
        pending   → validated | rejected
        validated → rejected | linked
        rejected  → pending   (re-open)
        linked    → validated (un-link)
    """

    status: str | None = Field(
        None,
        description="New status: validated | rejected | linked. Cannot set 'pending' directly.",
    )
    rejection_reason: str | None = Field(
        None,
        max_length=1000,
        description="Required when setting status to 'rejected'.",
    )
    huerto_id: str | None = Field(
        None,
        description="Huerto identifier. Set when status = 'linked'.",
    )

    @field_validator("status")
    @classmethod
    def _validate_status(cls, v: str | None) -> str | None:
        if v is None:
            return v
        allowed = _VALID_OBS_STATUSES - {"pending"}
        if v not in allowed:
            raise ValueError(
                f"status must be one of {sorted(allowed)}, got '{v}'"
            )
        return v


class ObservationListResponse(BaseModel):
    """Paginated list of citizen observations matching the query filters."""

    total: int = Field(..., description="Total records matching the filters.")
    limit: int
    offset: int
    items: list[ObservationOut]


# ── Alert schemas ─────────────────────────────────────────────────────────────


class AlertOut(BaseModel):
    """One ranked priority zone: the worst alert per huerto with aggregate info."""

    model_config = ConfigDict(from_attributes=True)

    unit_id: str = Field(..., description="Huerto identifier.")
    period: str = Field(..., description="Reference month YYYY-MM.")
    alert_type: str = Field(
        ...,
        description=(
            "Worst (highest-priority) alert type: VEGETATION_DECLINE | "
            "THERMAL_STRESS | MOISTURE_STRESS | COMPOSITE_CRITICAL."
        ),
    )
    severity: float = Field(..., description="Worst severity across all alerts for this unit.")
    uncertainty: float = Field(..., description="Worst uncertainty across all alerts.")
    confidence: float = Field(..., description="= 1 − uncertainty.")
    priority_score: float = Field(..., description="= severity × confidence.  Ranking key.")
    needs_verification: bool = Field(
        ...,
        description="True when any alert for this unit has uncertainty ≥ threshold.",
    )
    why: str = Field(..., description="Human-readable explanation of the primary alert.")
    evidence: dict[str, Any] = Field(
        default_factory=dict,
        description="Key metric values that triggered the primary alert.",
    )
    n_alerts: int = Field(1, description="Number of distinct alert types fired for this unit.")
    alert_types: str = Field(
        "",
        description="Pipe-separated list of all alert types for this unit (e.g. 'MOISTURE_STRESS|THERMAL_STRESS').",
    )
    computed_at: str | None = None


class AlertsResponse(BaseModel):
    """Ranked priority zones for a given period."""

    period: str | None = Field(None, description="Period that was queried (YYYY-MM).")
    total: int = Field(..., description="Number of priority zones returned.")
    available_periods: list[str] = Field(
        default_factory=list,
        description="All periods for which alert outputs exist.",
    )
    items: list[AlertOut]


# ── Error response schema ─────────────────────────────────────────────────────


class ErrorResponse(BaseModel):
    """Standard error response body returned for 4xx and 5xx errors."""

    error: str = Field(..., description="Short human-readable error summary.")
    detail: list[dict[str, Any]] = Field(
        default_factory=list,
        description=(
            "List of field-level validation errors.  Each entry has "
            "'field' (dotted path) and 'message' keys."
        ),
    )
