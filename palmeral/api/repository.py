"""
palmeral.api.repository
========================
Thin data-access layer for the read-only API.

Design contract
---------------
*  Reads only from ``data/outputs/`` and ``data/catalogue.yaml``.
*  No spatial computation at call time — all zonal statistics and composites
   are pre-computed by the pipeline.
*  All public methods are synchronous.  FastAPI runs them in a thread pool
   via ``run_in_executor`` (the default for sync route handlers) so they never
   block the event loop.
*  The repository is instantiated once in the FastAPI ``lifespan`` handler and
   stored on ``app.state.repo``.  Callers receive it via ``Depends(get_repo)``.

Replacing storage later
-----------------------
To switch from flat files to a database, replace each public method's
implementation.  The method signatures and return types form the storage
contract; ``app.py`` and tests depend only on this interface.
"""

from __future__ import annotations

import json
import logging
import math
import re
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from fastapi import Request

from palmeral.api.schemas import CogMetadata, LayerSummary, Settings

logger = logging.getLogger(__name__)

# Compiled regex for indicator output filenames:  IVP_2024-06_huertos.parquet
_IND_PARQUET_RE = re.compile(
    r"^(?P<code>IVP|IEH|IET|IEP)_(?P<period>\d{4}-\d{2})_huertos\.parquet$"
)
_IND_GPKG_RE = re.compile(
    r"^(?P<code>IVP|IEH|IET|IEP)_(?P<period>\d{4}-\d{2})_huertos\.gpkg$"
)
_ALERT_RE = re.compile(r"^alerts_(?P<period>\d{4}-\d{2})\.csv$")

# Columns to extract as "components" (indicator-specific; excluded from top-level fields)
_TOP_LEVEL_COLS = {
    "unit_id", "unit_type", "indicator_code", "period",
    "value", "value_normalized", "uncertainty", "is_reliable",
    "status", "computed_at",
}


# ── Helpers ───────────────────────────────────────────────────────────────────


def _nan_to_none(val: Any) -> Any:
    """Replace float NaN with None for JSON-safe serialisation."""
    if isinstance(val, float) and math.isnan(val):
        return None
    return val


def _row_to_record(row: pd.Series) -> dict[str, Any]:
    """
    Convert a DataFrame row to an API record dict.

    Top-level fields (unit_id, value, …) are promoted; everything else
    goes into ``components``.  NaN values become None throughout.
    """
    raw = {k: _nan_to_none(v) for k, v in row.items()}

    record: dict[str, Any] = {
        col: raw.get(col) for col in _TOP_LEVEL_COLS
    }
    record["components"] = {
        k: v for k, v in raw.items() if k not in _TOP_LEVEL_COLS
    }
    # Ensure unit_type has a default if absent from older Parquets.
    if not record.get("unit_type"):
        record["unit_type"] = "huerto"

    return record


def _catalogue_format_to_layer_type(fmt: str) -> str:
    """Map catalogue format strings to API layer type values."""
    fmt_lower = fmt.lower()
    if fmt_lower in ("cog", "geotiff", "tif", "tiff"):
        return "cog"
    if fmt_lower in ("geojson",):
        return "geojson"
    if fmt_lower in ("geopackage", "gpkg"):
        return "geojson"   # served as GeoJSON by this API
    if fmt_lower in ("parquet",):
        return "parquet"
    return "unknown"


def _expand_path_pattern(pattern: str, root: Path) -> tuple[Path, str]:
    """
    Split a catalogue ``path_pattern`` into (directory, glob_pattern).

    ``{YYYY-MM}`` placeholders become ``*`` for globbing.
    """
    glob_pattern = pattern.replace("{YYYY-MM}", "*")
    parts = glob_pattern.split("/")
    # Find the first glob-containing segment
    for i, part in enumerate(parts):
        if "*" in part:
            directory = root / "/".join(parts[:i])
            stem_glob = "/".join(parts[i:])
            return directory, stem_glob
    # Static file (no placeholder)
    full = root / glob_pattern
    return full.parent, full.name


def _periods_from_filenames(
    directory: Path, glob_pattern: str
) -> list[str]:
    """
    Scan *directory* for files matching *glob_pattern*, extract YYYY-MM tokens.

    Returns a sorted list of period strings.
    """
    period_re = re.compile(r"(\d{4}-\d{2})")
    periods: list[str] = []
    if not directory.exists():
        return periods
    for f in directory.glob(glob_pattern):
        m = period_re.search(f.name)
        if m:
            periods.append(m.group(1))
    return sorted(set(periods))


# ── Repository class ──────────────────────────────────────────────────────────


class Repository:
    """
    Read-only data-access layer.  One instance per process.

    Call ``startup()`` once (in the FastAPI lifespan handler) to build the
    internal index.  After that, all public methods are safe to call from
    concurrent request handlers.
    """

    def __init__(self, settings: Settings) -> None:
        self._root = settings.data_root
        self._indicators_dir = settings.indicators_dir
        self._alerts_dir = settings.alerts_dir
        self._geojson_dir = settings.geojson_dir
        self._catalogue_path = settings.catalogue_path
        self._api_version = settings.api_version

        # Index built on startup — treated as immutable after that.
        # {code: sorted list of period strings}
        self._indicator_index: dict[str, list[str]] = {}
        # {code: sorted list of period strings} — for GeoPackage layers
        self._indicator_gpkg_index: dict[str, list[str]] = {}
        # Sorted list of alert periods
        self._alert_periods: list[str] = []
        # Raw catalogue YAML entries
        self._catalogue: list[dict] = []

    # ── Startup ───────────────────────────────────────────────────────────────

    def startup(self) -> None:
        """
        Scan output directories and load catalogue.

        Must be called before any query method.  Thread-safe after completion
        (index is read-only from that point forward).
        """
        self._scan_indicator_parquets()
        self._scan_indicator_gpkgs()
        self._scan_alert_periods()
        self._load_catalogue()
        logger.info(
            "Repository startup complete. Indicator index: %s. Alerts: %s.",
            {k: len(v) for k, v in self._indicator_index.items()},
            len(self._alert_periods),
        )

    def _scan_indicator_parquets(self) -> None:
        idx: dict[str, list[str]] = {}
        if not self._indicators_dir.exists():
            self._indicator_index = idx
            return
        for f in sorted(self._indicators_dir.iterdir()):
            m = _IND_PARQUET_RE.match(f.name)
            if m:
                idx.setdefault(m.group("code"), []).append(m.group("period"))
        self._indicator_index = {k: sorted(v) for k, v in idx.items()}

    def _scan_indicator_gpkgs(self) -> None:
        idx: dict[str, list[str]] = {}
        if not self._indicators_dir.exists():
            self._indicator_gpkg_index = idx
            return
        for f in sorted(self._indicators_dir.iterdir()):
            m = _IND_GPKG_RE.match(f.name)
            if m:
                idx.setdefault(m.group("code"), []).append(m.group("period"))
        self._indicator_gpkg_index = {k: sorted(v) for k, v in idx.items()}

    def _scan_alert_periods(self) -> None:
        periods: list[str] = []
        if self._alerts_dir.exists():
            for f in sorted(self._alerts_dir.iterdir()):
                m = _ALERT_RE.match(f.name)
                if m:
                    periods.append(m.group("period"))
        self._alert_periods = sorted(set(periods))

    def _load_catalogue(self) -> None:
        if not self._catalogue_path.exists():
            logger.warning("Catalogue not found at %s.", self._catalogue_path)
            self._catalogue = []
            return
        with self._catalogue_path.open() as fh:
            data = yaml.safe_load(fh)
        self._catalogue = data.get("datasets", [])
        logger.debug("Loaded %d catalogue entries.", len(self._catalogue))

    # ── Health / meta ─────────────────────────────────────────────────────────

    def get_health_info(self) -> dict[str, Any]:
        """Return structured data for the health endpoint."""
        all_periods = sorted(
            {p for periods in self._indicator_index.values() for p in periods}
        )
        latest = all_periods[-1] if all_periods else None

        total_units_latest: int | None = None
        if latest and "IEP" in self._indicator_index and latest in self._indicator_index["IEP"]:
            try:
                p = self._indicators_dir / f"IEP_{latest}_huertos.parquet"
                total_units_latest = int(pd.read_parquet(p, columns=["unit_id"])["unit_id"].nunique())
            except Exception:
                pass

        return {
            "api_version": self._api_version,
            "data_root": str(self._root),
            "indicators_index": self._indicator_index,
            "latest_period": latest,
            "total_units_latest": total_units_latest,
            "alerts_latest_period": self._alert_periods[-1] if self._alert_periods else None,
        }

    # ── Indicator queries ─────────────────────────────────────────────────────

    def query_indicators(
        self,
        code: str | None = None,
        period: str | None = None,
        unit_type: str | None = None,
        limit: int = 1000,
        offset: int = 0,
    ) -> tuple[int, list[dict[str, Any]]]:
        """
        Query indicator records with optional filters.

        Parameters
        ----------
        code : str | None
            Filter by indicator code (case-insensitive): IVP | IEH | IET | IEP.
        period : str | None
            Filter by exact period YYYY-MM.
        unit_type : str | None
            Filter by unit type ('huerto' | 'grid').
        limit, offset : int
            Pagination.

        Returns
        -------
        tuple[int, list[dict]]
            (total_matching_rows, page_of_records)
        """
        files: list[Path] = []
        for c, periods in self._indicator_index.items():
            if code and c != code.upper():
                continue
            for p in sorted(periods):
                if period and p != period:
                    continue
                f = self._indicators_dir / f"{c}_{p}_huertos.parquet"
                if f.exists():
                    files.append(f)

        if not files:
            return 0, []

        dfs: list[pd.DataFrame] = []
        for f in files:
            try:
                df = pd.read_parquet(f)
                dfs.append(df)
            except Exception:
                logger.exception("Failed to read %s", f.name)

        if not dfs:
            return 0, []

        combined = pd.concat(dfs, ignore_index=True)

        if unit_type and "unit_type" in combined.columns:
            combined = combined[combined["unit_type"] == unit_type]

        total = len(combined)
        page = combined.iloc[offset : offset + limit]
        records = [_row_to_record(row) for _, row in page.iterrows()]
        return total, records

    def get_unit_history(self, unit_id: str) -> list[dict[str, Any]]:
        """
        Load all indicator records for one spatial unit across all periods and codes.

        Uses per-file predicate pushdown when the Parquet file supports it,
        so only matching rows are loaded into memory.

        Parameters
        ----------
        unit_id : str
            Huerto identifier.

        Returns
        -------
        list[dict]
            Records sorted by (period, indicator_code).  Empty list if the
            unit has no data yet.
        """
        results: list[dict[str, Any]] = []

        for code, periods in self._indicator_index.items():
            for p in sorted(periods):
                f = self._indicators_dir / f"{code}_{p}_huertos.parquet"
                if not f.exists():
                    continue
                try:
                    df = pd.read_parquet(f, filters=[("unit_id", "==", unit_id)])
                    for _, row in df.iterrows():
                        results.append(_row_to_record(row))
                except Exception:
                    logger.exception("Failed reading %s for unit %s", f.name, unit_id)

        results.sort(key=lambda r: (r.get("period", ""), r.get("indicator_code", "")))
        return results

    def unit_exists(self, unit_id: str) -> bool:
        """Return True if *unit_id* appears in any indicator output file."""
        for code, periods in self._indicator_index.items():
            if not periods:
                continue
            # Check only the latest period for speed.
            latest_p = periods[-1]
            f = self._indicators_dir / f"{code}_{latest_p}_huertos.parquet"
            try:
                df = pd.read_parquet(f, columns=["unit_id"],
                                     filters=[("unit_id", "==", unit_id)])
                if not df.empty:
                    return True
            except Exception:
                pass
        return False

    def get_timeseries(
        self,
        unit_id: str,
        code: str,
        start: str | None = None,
        end: str | None = None,
    ) -> list[dict[str, Any]]:
        """
        Return an ordered time series for one spatial unit and one indicator.

        Uses per-file predicate pushdown so only matching rows are loaded.

        Parameters
        ----------
        unit_id : str
            Huerto identifier.
        code : str
            Indicator code (IVP | IEH | IET | IEP).
        start, end : str | None
            Optional YYYY-MM bounds (inclusive on both ends).

        Returns
        -------
        list[dict]
            Sorted by period ascending.  Each dict has keys:
            ``period``, ``value``, ``value_normalized``, ``uncertainty``,
            ``is_reliable``.  Empty list if no data is found.
        """
        code = code.upper()
        periods = list(self._indicator_index.get(code, []))
        if start:
            periods = [p for p in periods if p >= start]
        if end:
            periods = [p for p in periods if p <= end]

        points: list[dict[str, Any]] = []
        for p in sorted(periods):
            f = self._indicators_dir / f"{code}_{p}_huertos.parquet"
            if not f.exists():
                continue
            try:
                df = pd.read_parquet(f, filters=[("unit_id", "==", unit_id)])
                if df.empty:
                    continue
                row = df.iloc[0]
                is_reliable: bool | None = None
                if "is_reliable" in row.index:
                    raw_rel = row["is_reliable"]
                    if raw_rel is not None and not (
                        isinstance(raw_rel, float) and math.isnan(raw_rel)
                    ):
                        is_reliable = bool(raw_rel)
                points.append(
                    {
                        "period": p,
                        "value": _nan_to_none(row.get("value")),
                        "value_normalized": _nan_to_none(row.get("value_normalized")),
                        "uncertainty": _nan_to_none(row.get("uncertainty")),
                        "is_reliable": is_reliable,
                    }
                )
            except Exception:
                logger.exception(
                    "Timeseries read failed: unit=%s code=%s period=%s", unit_id, code, p
                )

        return points

    # ── Alerts ───────────────────────────────────────────────────────────────

    def get_alerts(
        self,
        period: str | None = None,
        limit: int = 100,
        min_priority: float = 0.0,
    ) -> dict[str, Any]:
        """
        Return ranked priority zones for one period.

        Reads ``priority_zones_{period}.csv`` (one row per huerto, pre-ranked)
        and optionally enriches evidence from ``alerts_{period}.csv``.

        Returns
        -------
        dict with keys: period, total, available_periods, items
        """
        if period is None:
            period = self._alert_periods[-1] if self._alert_periods else None

        if period is None:
            return {
                "period": None,
                "total": 0,
                "available_periods": self._alert_periods,
                "items": [],
            }

        pz_path = self._alerts_dir / f"priority_zones_{period}.csv"
        alerts_path = self._alerts_dir / f"alerts_{period}.csv"

        items: list[dict[str, Any]] = []

        if not pz_path.exists():
            return {
                "period": period,
                "total": 0,
                "available_periods": self._alert_periods,
                "items": [],
            }

        try:
            pz_df = pd.read_csv(pz_path)

            # Build evidence map from full alerts CSV (best alert per unit).
            evidence_map: dict[str, dict] = {}
            if alerts_path.exists():
                try:
                    a_df = pd.read_csv(alerts_path)
                    for uid, grp in a_df.groupby("unit_id"):
                        idx = grp["priority_score"].idxmax()
                        ev_raw = grp.loc[idx, "evidence_json"]
                        try:
                            evidence_map[str(uid)] = (
                                json.loads(ev_raw) if isinstance(ev_raw, str) else {}
                            )
                        except Exception:
                            evidence_map[str(uid)] = {}
                except Exception:
                    logger.debug("Could not load evidence from alerts CSV for %s", period)

            if min_priority > 0:
                pz_df = pz_df[pz_df["priority_score"] >= min_priority]

            pz_df = pz_df.sort_values("priority_score", ascending=False).head(limit)

            for _, row in pz_df.iterrows():
                uid = str(row.get("unit_id", ""))
                unc = float(row.get("max_uncertainty", 0.0))
                sev = float(row.get("max_severity", 0.0))
                ps = float(row.get("priority_score", 0.0))
                alert_types_str = str(row.get("alert_types", ""))
                primary_type = alert_types_str.split("|")[0] if alert_types_str else ""
                items.append(
                    {
                        "unit_id": uid,
                        "period": period,
                        "alert_type": primary_type,
                        "severity": round(sev, 4),
                        "uncertainty": round(unc, 4),
                        "confidence": round(1.0 - unc, 4),
                        "priority_score": round(ps, 4),
                        "needs_verification": bool(row.get("any_needs_verification", False)),
                        "why": str(row.get("why", "")),
                        "n_alerts": int(row.get("n_alerts", 1)),
                        "alert_types": alert_types_str,
                        "evidence": evidence_map.get(uid, {}),
                        "computed_at": None,
                    }
                )
        except Exception:
            logger.exception("Failed to load priority zones for period %s", period)

        return {
            "period": period,
            "total": len(items),
            "available_periods": self._alert_periods,
            "items": items,
        }

    # ── Layer catalogue ───────────────────────────────────────────────────────

    def list_layers(self) -> list[dict[str, Any]]:
        """
        Build a combined layer list from:
        1. ``data/catalogue.yaml`` entries
        2. Auto-discovered indicator GeoPackages in ``data/outputs/indicators/``

        Returns
        -------
        list[dict]
            Dicts matching the ``LayerSummary`` schema.
        """
        layers: list[dict[str, Any]] = []
        seen_ids: set[str] = set()

        # ── 1. Catalogue entries ──────────────────────────────────────────────
        for entry in self._catalogue:
            layer = self._catalogue_entry_to_layer(entry)
            layers.append(layer)
            seen_ids.add(layer["id"])

        # ── 2. Auto-discovered indicator GeoPackage layers ────────────────────
        for code, periods in sorted(self._indicator_gpkg_index.items()):
            layer_id = f"indicators-{code.lower()}"
            if layer_id in seen_ids:
                continue
            layers.append(
                {
                    "id": layer_id,
                    "title": f"{code} — Per-Huerto Indicator (all periods)",
                    "description": (
                        f"Auto-discovered GeoPackage outputs for indicator {code}. "
                        "Query individual periods via GET /api/layers/"
                        f"indicators/{code}/{{period}}."
                    ),
                    "type": "geojson",
                    "indicator_codes": [code],
                    "period": None,
                    "period_range": {"first": periods[0], "last": periods[-1]},
                    "available": True,
                    "path_hint": str(
                        self._indicators_dir.relative_to(self._root)
                        / f"{code}_{{YYYY-MM}}_huertos.gpkg"
                    ),
                    "source": "derived",
                    "cadence": "monthly",
                    "license": "CC-BY 4.0",
                }
            )
            seen_ids.add(layer_id)

        return layers

    def _catalogue_entry_to_layer(self, entry: dict) -> dict[str, Any]:
        """Convert a raw catalogue YAML entry to a LayerSummary-compatible dict."""
        raw_format = entry.get("format", "")
        layer_type = _catalogue_format_to_layer_type(raw_format)
        path_pattern = entry.get("path_pattern") or ""

        # Check availability and discover periods.
        available = False
        period_range: dict[str, str] | None = None
        if path_pattern:
            directory, glob_pat = _expand_path_pattern(path_pattern, self._root)
            if directory.exists():
                periods = _periods_from_filenames(directory, glob_pat)
                if periods:
                    available = True
                    period_range = {"first": periods[0], "last": periods[-1]}
                elif not any(c in path_pattern for c in ("{YYYY-MM}",)):
                    # Static file — just check existence.
                    full_path = self._root / path_pattern
                    available = full_path.exists()

        return {
            "id": entry.get("id", ""),
            "title": entry.get("title", ""),
            "description": (entry.get("description") or "").strip(),
            "type": layer_type,
            "indicator_codes": entry.get("indicator_codes") or [],
            "period": None,
            "period_range": period_range,
            "available": available,
            "path_hint": path_pattern,
            "source": entry.get("source"),
            "cadence": entry.get("cadence"),
            "license": entry.get("license"),
        }

    # ── Layer detail ──────────────────────────────────────────────────────────

    def get_layer_geojson(
        self,
        layer_id: str,
        period: str | None = None,
    ) -> dict[str, Any] | None:
        """
        Return a GeoJSON FeatureCollection dict for a vector layer.

        For indicator layers, provide ``period`` to select a specific month.
        For catalogue layers, the period is resolved from the path_pattern.

        Returns None if the file does not exist.
        """
        # ── Indicator layer: indicators/{CODE}/{period} ───────────────────────
        ind_match = re.match(
            r"^indicators/(?P<code>IVP|IEH|IET|IEP)/(?P<period>\d{4}-\d{2})$",
            layer_id,
        )
        if ind_match:
            code = ind_match.group("code")
            p = ind_match.group("period")
            gpkg = self._indicators_dir / f"{code}_{p}_huertos.gpkg"
            return self._read_gpkg_to_geojson(gpkg)

        # ── Catalogue-registered layer ────────────────────────────────────────
        entry = next((e for e in self._catalogue if e.get("id") == layer_id), None)
        if entry is None:
            return None

        path_pattern = entry.get("path_pattern", "")
        if not path_pattern:
            return None

        if period:
            resolved = path_pattern.replace("{YYYY-MM}", period)
            full_path = self._root / resolved
        else:
            # No period given — try to find the latest available file.
            directory, glob_pat = _expand_path_pattern(path_pattern, self._root)
            periods = _periods_from_filenames(directory, glob_pat)
            if periods:
                resolved = path_pattern.replace("{YYYY-MM}", periods[-1])
                full_path = self._root / resolved
            else:
                # Static file (no placeholder).
                full_path = self._root / path_pattern

        return self._read_gpkg_to_geojson(full_path)

    def get_cog_metadata(
        self,
        layer_id: str,
        period: str | None = None,
    ) -> dict[str, Any] | None:
        """
        Return COG metadata dict for a raster layer.

        Only the file header is read (no pixel data loaded).

        Returns None when the file cannot be found or opened.
        """
        entry = next((e for e in self._catalogue if e.get("id") == layer_id), None)
        if entry is None:
            return None

        path_pattern = entry.get("path_pattern", "")
        if not path_pattern:
            return None

        if period:
            resolved = path_pattern.replace("{YYYY-MM}", period)
            cog_path = self._root / resolved
        else:
            directory, glob_pat = _expand_path_pattern(path_pattern, self._root)
            periods = _periods_from_filenames(directory, glob_pat)
            if periods:
                cog_path = self._root / path_pattern.replace("{YYYY-MM}", periods[-1])
            else:
                cog_path = self._root / path_pattern

        if not cog_path.exists():
            return None

        return self._read_cog_metadata(cog_path, entry.get("title", layer_id))

    # ── Private file readers ──────────────────────────────────────────────────

    def _read_gpkg_to_geojson(self, path: Path) -> dict[str, Any] | None:
        """
        Read a GeoPackage and return a GeoJSON FeatureCollection dict.

        The GeoPackage is re-projected to EPSG:4326 (web CRS) before
        serialisation.  Returns None if the file does not exist.
        """
        if not path.exists():
            logger.debug("GeoPackage not found: %s", path)
            return None

        try:
            import geopandas as gpd

            gdf = gpd.read_file(path)
            if gdf.crs is None or gdf.crs.to_epsg() != 4326:
                gdf = gdf.to_crs("EPSG:4326")
            # Replace NaN with None so json.loads doesn't choke.
            gdf = gdf.where(gdf.notna(), other=None)
            return json.loads(gdf.to_json())
        except Exception:
            logger.exception("Failed to read GeoPackage %s", path)
            return None

    def _read_cog_metadata(self, path: Path, title: str) -> dict[str, Any] | None:
        """Read rasterio metadata from a COG header (no pixel data)."""
        try:
            import rasterio
            from rasterio.warp import transform_bounds

            with rasterio.open(path) as src:
                try:
                    bbox_4326 = list(
                        transform_bounds(src.crs, "EPSG:4326", *src.bounds)
                    )
                except Exception:
                    bbox_4326 = list(src.bounds)

                rel_path = str(path.relative_to(self._root))
                return {
                    "path": rel_path,
                    "crs": src.crs.to_string() if src.crs else "unknown",
                    "bbox_4326": [round(v, 6) for v in bbox_4326],
                    "width": src.width,
                    "height": src.height,
                    "n_bands": src.count,
                    "dtype": str(src.dtypes[0]),
                    "nodata": float(src.nodata) if src.nodata is not None else None,
                    "tile_url_template": (
                        "TODO — deploy TiTiler and use: "
                        f"/tiler/cog/tiles/{{z}}/{{x}}/{{y}}?url={rel_path}"
                    ),
                }
        except Exception:
            logger.exception("Failed to read COG metadata for %s", path)
            return None

    # ── Convenience accessors used by the health endpoint ─────────────────────

    @property
    def indicator_index(self) -> dict[str, list[str]]:
        return self._indicator_index

    @property
    def alert_periods(self) -> list[str]:
        return self._alert_periods


# ── Dependency factory ────────────────────────────────────────────────────────


def get_repo(request: Request) -> Repository:
    """
    FastAPI dependency — returns the shared Repository from ``app.state``.

    Usage::

        @app.get("/api/indicators")
        def list_indicators(repo: Repository = Depends(get_repo)):
            ...
    """
    return request.app.state.repo
