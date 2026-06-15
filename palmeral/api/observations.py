"""
palmeral.api.observations
=========================
SQLite-backed store for citizen-submitted ground observations.

Storage choice
--------------
SQLite is chosen for its zero-infrastructure footprint.  WAL journal mode
allows concurrent reads alongside a single writer — the typical access pattern
during field events (many mobile GET reads, occasional POST from observers).

Photo upload plan (v2)
-----------------------
``photo_ref`` is currently a plain string — a filename or object-storage key
for a photo the client has already uploaded through a separate channel.
When native photo upload is added in v2:

1.  Add ``POST /api/observations/{id}/photo`` (multipart/form-data).
2.  Validate MIME type (JPEG / HEIC only) and file size (< 10 MB).
3.  Upload the file to an S3-compatible store (e.g. MinIO) and write the
    resulting object key to ``photo_ref``.
4.  Add a signed-URL helper so the frontend fetches the photo directly from
    storage, bypassing the API server.

Migration to PostgreSQL
-----------------------
Change the SQLite URL to a ``postgresql+psycopg2://`` URL and drop the WAL
pragma call.  The SQLModel table definition and all query methods stay the same.
"""
from __future__ import annotations

import logging
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import Request
from sqlalchemy import func
from sqlmodel import Field, Session, SQLModel, create_engine, select

logger = logging.getLogger(__name__)


# ── Database model ────────────────────────────────────────────────────────────


class ObservationDB(SQLModel, table=True):
    """
    One citizen observation row.

    Enum-valued columns (category, status) are stored as plain strings so
    SQLite can handle them without Pydantic enum coercion at the ORM layer.
    """

    __tablename__ = "observations"

    id: str = Field(
        default_factory=lambda: str(uuid.uuid4()),
        primary_key=True,
        description="UUID v4 observation identifier.",
    )
    lat: float = Field(description="Latitude in EPSG:4326.")
    lon: float = Field(description="Longitude in EPSG:4326.")
    huerto_id: str | None = Field(
        default=None,
        description=(
            "Huerto resolved via spatial join.  "
            "Set by the moderation step, not by the submitter."
        ),
    )
    category: str = Field(
        description="damage | drought_sign | healthy | pest | flooding | other",
    )
    description: str = Field(description="Free-text observer note (max 2 000 chars).")
    photo_ref: str | None = Field(
        default=None,
        description=(
            "Object-storage key or filename of the attached photo.  "
            "See module docstring for the v2 upload plan."
        ),
    )
    status: str = Field(
        default="pending",
        description="pending | validated | rejected | linked",
    )
    rejection_reason: str | None = Field(
        default=None,
        description="Required when status is 'rejected'; set by the moderator.",
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
    )
    reviewed_at: datetime | None = Field(default=None)


# ── Store ─────────────────────────────────────────────────────────────────────


class ObservationStore:
    """
    Thin wrapper around a SQLite database for citizen observations.

    One instance lives on ``app.state.obs_store`` for the lifetime of the
    process.  All methods are synchronous; FastAPI's default thread pool
    runs them without blocking the event loop.
    """

    def __init__(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._db_path = db_path
        url = f"sqlite:///{db_path}"
        self._engine = create_engine(
            url,
            connect_args={"check_same_thread": False},
        )
        SQLModel.metadata.create_all(self._engine)
        # WAL mode is persistent for the SQLite file; calling once at startup
        # is enough.  It improves concurrent read throughput significantly.
        with sqlite3.connect(str(db_path)) as raw_con:
            raw_con.execute("PRAGMA journal_mode=WAL")
        logger.info("ObservationStore ready at %s", db_path)

    # ── Writes ────────────────────────────────────────────────────────────────

    def create(self, data: dict[str, Any]) -> ObservationDB:
        """Insert a new observation and return the persisted row."""
        obs = ObservationDB(**data)
        with Session(self._engine) as session:
            session.add(obs)
            session.commit()
            session.refresh(obs)
        return obs

    def update(self, obs_id: str, updates: dict[str, Any]) -> ObservationDB:
        """Apply partial updates to an observation and return the updated row."""
        with Session(self._engine) as session:
            obs = session.get(ObservationDB, obs_id)
            if obs is None:
                raise KeyError(f"Observation '{obs_id}' not found.")
            for key, value in updates.items():
                setattr(obs, key, value)
            session.add(obs)
            session.commit()
            session.refresh(obs)
        return obs

    # ── Reads ─────────────────────────────────────────────────────────────────

    def get(self, obs_id: str) -> ObservationDB | None:
        """Return one observation by primary-key id, or None if not found."""
        with Session(self._engine) as session:
            return session.get(ObservationDB, obs_id)

    def list_observations(
        self,
        status: str | None = None,
        category: str | None = None,
        bbox: tuple[float, float, float, float] | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[int, list[ObservationDB]]:
        """
        Query observations with optional filters and pagination.

        Parameters
        ----------
        status : str | None
            Filter by moderation status: 'pending' | 'validated' | 'rejected'.
        category : str | None
            Filter by observation category.
        bbox : tuple[float, float, float, float] | None
            Bounding-box filter as ``(west, south, east, north)`` in EPSG:4326.
            Rows outside the box are excluded.
        limit, offset : int
            Standard pagination parameters.

        Returns
        -------
        tuple[int, list[ObservationDB]]
            ``(total_matching, page_of_rows)``
        """
        with Session(self._engine) as session:
            stmt = select(ObservationDB)

            if status:
                stmt = stmt.where(ObservationDB.status == status)
            if category:
                stmt = stmt.where(ObservationDB.category == category)
            if bbox:
                west, south, east, north = bbox
                stmt = stmt.where(
                    ObservationDB.lon >= west,
                    ObservationDB.lon <= east,
                    ObservationDB.lat >= south,
                    ObservationDB.lat <= north,
                )

            all_rows = session.exec(
                stmt.order_by(ObservationDB.created_at.desc())
            ).all()

        total = len(all_rows)
        page = all_rows[offset : offset + limit]
        return total, list(page)


# ── Dependency factory ────────────────────────────────────────────────────────


def get_observation_store(request: Request) -> ObservationStore:
    """
    FastAPI dependency — returns the shared ObservationStore from ``app.state``.

    Usage::

        @app.post("/api/observations")
        def create_obs(
            body: ObservationCreate,
            store: Annotated[ObservationStore, Depends(get_observation_store)],
        ) -> ObservationOut:
            ...
    """
    return request.app.state.obs_store
