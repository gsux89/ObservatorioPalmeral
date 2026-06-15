"""
palmeral.schemas
================
Pydantic v2 data contracts for all structured data flowing through the pipeline.

Three top-level domain models
------------------------------
IndicatorRecord     — one row in a per-huerto / per-grid indicator table
MetadataEntry       — provenance record for one processed product (raster or vector)
CitizenObservation  — one ground observation submitted by a user

These models are used for:
* Validating DataFrames before writing to GeoPackage / Parquet
* Defining FastAPI response schemas (palmeral.api imports from here)
* Cross-checking data quality in tests (pandera can wrap these via model_fields)

Indicator codes (see docs/data-sources/naming-conventions.md)
--------------------------------------------------------------
IVP  Índice de Vitalidad del Palmeral     NDVI-based photosynthetic activity
IEH  Índice de Estrés Hídrico             Spectral + climate water-stress composite
IET  Índice de Estrés Térmico             LST spatial + temporal anomaly composite
IEP  Índice de Estado del Palmeral        Top-level composite: combines IVP, IEH, IET

Note: precipitation anomaly (formerly labelled IEP) feeds into IEH as one of
four components.  It is not a standalone indicator code.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# ── Enumerations ──────────────────────────────────────────────────────────────


class UnitType(str, Enum):
    huerto = "huerto"
    grid = "grid"


class IndicatorCode(str, Enum):
    IVP = "IVP"  # Índice de Vitalidad del Palmeral (NDVI + NDMI composite)
    IEH = "IEH"  # Índice de Estrés Hídrico (spectral + climate composite)
    IET = "IET"  # Índice de Estrés Térmico (LST spatial + temporal composite)
    IEP = "IEP"  # Índice de Estado del Palmeral (top-level composite)


class DataSource(str, Enum):
    sentinel2 = "sentinel2-l2a"
    landsat8 = "landsat-8-c2-l2"
    landsat9 = "landsat-9-c2-l2"
    landsat89 = "landsat-89-c2-l2"  # blended 8+9 composite
    era5 = "era5-reanalysis"
    derived = "derived"  # computed from multiple sources
    gee = "gee-export"  # Google Earth Engine export


class ObservationCategory(str, Enum):
    damage = "damage"  # visible physical damage to palms
    drought_sign = "drought_sign"  # visible drought symptoms (yellowing, wilting)
    healthy = "healthy"  # looks healthy
    pest = "pest"  # pest or disease sign
    flooding = "flooding"  # water accumulation or excess irrigation
    other = "other"


class ObservationStatus(str, Enum):
    pending = "pending"  # submitted, awaiting moderator review
    validated = "validated"  # confirmed as valid by moderator
    rejected = "rejected"  # flagged as invalid or off-topic


class ProductFormat(str, Enum):
    gpkg = "gpkg"
    parquet = "parquet"
    geojson = "geojson"
    cog = "cog"
    csv = "csv"
    json = "json"


# ── Shared validators ─────────────────────────────────────────────────────────

_PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _check_period(v: str) -> str:
    if not _PERIOD_RE.match(v):
        raise ValueError(f"period must be YYYY-MM (e.g. '2024-06'), got '{v}'")
    return v


# ── IndicatorRecord ───────────────────────────────────────────────────────────


class IndicatorRecord(BaseModel):
    """
    One observation of an indicator for a spatial unit in a given month.

    This is the atomic row type for both GeoPackage attribute tables (spatial,
    joined to the huerto geometry) and long-format Parquet time-series files
    (tabular, no geometry).

    Uncertainty note
    ----------------
    ``uncertainty`` is a normalised [0, 1] estimate that combines pixel-level
    quality (cloud/shadow fraction) and spatial coverage (n_valid_pixels vs.
    total pixels in the unit).  0.0 = reliable; 1.0 = completely unreliable.
    Values above the threshold in config.yaml trigger a flag in the dashboard.

    ``value_normalized`` rescales the raw value to [0, 1] using the per-unit
    historical range so that different indicators can be overlaid on the same
    colour ramp.  It is None when the 3-year baseline period is incomplete.
    """

    model_config = ConfigDict(use_enum_values=True, populate_by_name=True)

    unit_id: str = Field(
        ...,
        min_length=1,
        description="Identifier of the spatial unit (huerto_id or grid_id).",
    )
    unit_type: UnitType = Field(
        ...,
        description="Spatial unit type: 'huerto' or 'grid'.",
    )
    indicator_code: IndicatorCode = Field(
        ...,
        description="Indicator code: IVP | IEH | IET | IEP.",
    )
    period: str = Field(
        ...,
        description="Reference month in YYYY-MM format.",
        examples=["2024-06", "2023-08"],
    )
    value: float = Field(
        ...,
        description=(
            "Raw indicator value in natural units: "
            "NDVI in [-1, 1], NDWI in [-1, 1], LST in °C, ERA5 anomaly in mm."
        ),
    )
    value_normalized: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description=(
            "Raw value rescaled to [0, 1] using the historical range for this unit. "
            "None when the 3-year baseline is not yet available."
        ),
    )
    n_valid_pixels: int = Field(
        ...,
        ge=0,
        description="Count of valid (non-cloud-masked) pixels in the zonal statistic.",
    )
    cloud_fraction: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="Fraction of pixels masked due to cloud or cloud shadow in the composite.",
    )
    uncertainty: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description=(
            "Normalised uncertainty [0, 1]: combines cloud fraction and pixel coverage. "
            "None if not yet computed for this record."
        ),
    )
    source: DataSource = Field(
        ...,
        description="Primary EO data source used to compute this indicator.",
    )
    n_scenes: int | None = Field(
        default=None,
        ge=1,
        description="Number of scenes composited to produce the monthly value.",
    )
    computed_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="UTC timestamp when this record was computed.",
    )

    @field_validator("period", mode="before")
    @classmethod
    def validate_period(cls, v: str) -> str:
        return _check_period(v)

    @property
    def is_reliable(self) -> bool:
        """True if this record passes basic quality thresholds.

        Unreliable records are shown in the dashboard with a strikethrough
        and excluded from trend calculations.
        """
        if self.n_valid_pixels < 5:
            return False
        if self.uncertainty is not None and self.uncertainty > 0.7:
            return False
        return True


# ── MetadataEntry ─────────────────────────────────────────────────────────────


class MetadataEntry(BaseModel):
    """
    Provenance record for one processed raster or vector product.

    One MetadataEntry is written per output file per processing run and
    accumulated in data/outputs/meta/.  These files are committed to git
    (they are small) and form the audit trail for data quality reviews.

    A 'product' here is any pipeline output: a monthly GeoPackage of per-huerto
    NDVI values, a COG composite, a GeoJSON for the API, etc.
    """

    model_config = ConfigDict(use_enum_values=True)

    product_id: str = Field(
        ...,
        min_length=1,
        description=(
            "Unique product identifier following the naming convention: "
            "{variable}_{source}_{cadence}_{period}_{unit}, "
            "e.g. 'ndvi_s2_monthly_2024-06_huerto'."
        ),
    )
    layer_name: str = Field(
        ...,
        description="Layer name inside a GeoPackage, or file stem for single-layer formats.",
    )
    description: str = Field(
        ...,
        description="Human-readable description of the product contents.",
    )
    indicator_code: IndicatorCode | None = Field(
        default=None,
        description="Indicator this product contributes to; None for ancillaries.",
    )
    source: DataSource = Field(
        ...,
        description="Primary EO or climate data source.",
    )
    period: str | None = Field(
        default=None,
        description="Reference period YYYY-MM for monthly products; None for static layers.",
    )
    spatial_unit: str = Field(
        ...,
        description="Spatial aggregation unit: 'huerto', 'grid_100m', 'scene', etc.",
    )
    format: ProductFormat = Field(..., description="Output file format.")
    crs: str = Field(
        default="EPSG:25830",
        pattern=r"^EPSG:\d+$",
        description="CRS of the output file as an EPSG code string.",
    )
    path: str = Field(
        ...,
        description="File path relative to the project root.",
    )
    n_features: int | None = Field(
        default=None,
        ge=0,
        description="Number of vector features or raster bands.",
    )
    n_valid_units: int | None = Field(
        default=None,
        ge=0,
        description="Number of spatial units with at least one valid observation.",
    )
    cloud_cover_mean_pct: float | None = Field(
        default=None,
        ge=0.0,
        le=100.0,
        description="Mean cloud cover percentage across composited scenes.",
    )
    n_scenes_composited: int | None = Field(
        default=None,
        ge=0,
        description="Number of scenes used to build the composite.",
    )
    is_complete: bool = Field(
        default=True,
        description=(
            "False when coverage is below the configured minimum threshold. "
            "Incomplete products are written and flagged, not suppressed."
        ),
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="UTC timestamp of product creation.",
    )
    pipeline_version: str = Field(
        default="0.1.0",
        description="Version of the palmeral package that created this product.",
    )

    @field_validator("period", mode="before")
    @classmethod
    def validate_period(cls, v: str | None) -> str | None:
        return None if v is None else _check_period(v)


# ── CitizenObservation ────────────────────────────────────────────────────────


class CitizenObservation(BaseModel):
    """
    A ground-level observation submitted by a citizen, palmerero, or ranger.

    Citizen science is deferred to v2 (see docs/product/modules.md), but this
    model is defined now so the API response schema and any future database
    table are derived from the same source of truth.

    Observations are not automatically trusted.  A moderator must set
    ``status = 'validated'`` before an observation can be linked to EO
    indicator anomalies.  Rejected observations must carry a reason.
    """

    model_config = ConfigDict(use_enum_values=True)

    id: str = Field(
        ...,
        min_length=1,
        description="Unique observation identifier (UUID v4 recommended).",
    )
    lat: float = Field(
        ...,
        ge=-90.0,
        le=90.0,
        description="Latitude in WGS 84 (EPSG:4326). Captured from device GPS.",
    )
    lon: float = Field(
        ...,
        ge=-180.0,
        le=180.0,
        description="Longitude in WGS 84 (EPSG:4326). Captured from device GPS.",
    )
    huerto_id: str | None = Field(
        default=None,
        description=(
            "huerto_id resolved via spatial join with the huerto layer. "
            "None until assigned by the moderation or batch spatial-join step."
        ),
    )
    category: ObservationCategory = Field(
        ...,
        description="Observation category: damage | drought_sign | healthy | pest | flooding | other.",
    )
    description: str = Field(
        ...,
        max_length=2000,
        description="Free-text description from the observer (max 2 000 characters).",
    )
    photo_ref: str | None = Field(
        default=None,
        description=(
            "Filename or object-storage key of the attached photo. "
            "None if no photo was submitted."
        ),
    )
    status: ObservationStatus = Field(
        default=ObservationStatus.pending,
        description="Moderation status: pending | validated | rejected.",
    )
    rejection_reason: str | None = Field(
        default=None,
        max_length=500,
        description="Required when status is 'rejected'; set by the moderator.",
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="UTC timestamp when the observation was submitted.",
    )
    reviewed_at: datetime | None = Field(
        default=None,
        description="UTC timestamp when a moderator last changed the status.",
    )

    @model_validator(mode="after")
    def _rejection_requires_reason(self) -> "CitizenObservation":
        if self.status == ObservationStatus.rejected and not self.rejection_reason:
            raise ValueError("rejection_reason is required when status is 'rejected'.")
        return self

    @model_validator(mode="after")
    def _reviewed_at_required_when_not_pending(self) -> "CitizenObservation":
        if self.status != ObservationStatus.pending and self.reviewed_at is None:
            raise ValueError(
                f"reviewed_at must be set when status is '{self.status}'."
            )
        return self
