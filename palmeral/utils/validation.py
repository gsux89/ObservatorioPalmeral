"""
palmeral.utils.validation
=========================
Cross-pipeline validation helpers — CRS, geometry, schema conformance, and
missing-data reporting.

These functions are reused across pipeline modules and the test suite.
They raise on failure (fail-fast) rather than returning bool so callers
behave like asserts at domain boundaries.

Usage examples::

    from palmeral.utils.validation import assert_crs, validate_indicator_schema

    assert_crs(huertos_gdf)                         # default: EPSG:25830
    assert_crs(iep_gdf, expected="EPSG:4326")

    errors = validate_indicator_schema(df, "IEP", strict=True)
    if errors:
        raise ValueError("\\n".join(errors))
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

import pandas as pd

logger = logging.getLogger(__name__)

# ── CRS constants ──────────────────────────────────────────────────────────────
# All raster processing (zonal stats, COG generation) must use ANALYSIS_CRS.
# All deliverable GeoPackages, GeoJSON, and API layers use OUTPUT_CRS.

ANALYSIS_CRS = "EPSG:25830"   # UTM zone 30N — matches GDAL/rasterstats ops
OUTPUT_CRS   = "EPSG:4326"    # WGS 84 geographic — web delivery

# ── Schema constants ───────────────────────────────────────────────────────────

_INDICATOR_REQUIRED_COLS: dict[str, list[str]] = {
    "IVP": ["unit_id", "period", "value", "value_normalized", "uncertainty", "is_reliable"],
    "IEH": ["unit_id", "period", "value", "value_normalized", "uncertainty", "is_reliable"],
    "IET": ["unit_id", "period", "value", "value_normalized", "uncertainty", "is_reliable"],
    "IEP": [
        "unit_id", "period", "value", "value_normalized",
        "uncertainty", "is_reliable", "status",
    ],
}

_VALID_IEP_STATUSES = frozenset({"good", "watch", "concern", "critical", "unknown"})

_PARQUET_RE = re.compile(
    r"^(?P<code>IVP|IEH|IET|IEP)_(?P<period>\d{4}-\d{2})_huertos\.parquet$"
)
_PERIOD_RE = re.compile(r"^\d{4}-\d{2}$")
_EPSG_RE   = re.compile(r"EPSG:(\d+)", re.IGNORECASE)


# ── CRS helpers ────────────────────────────────────────────────────────────────


def _epsg_code(crs: Any) -> int | None:
    """Extract the EPSG integer from a pyproj or rasterio CRS object."""
    if hasattr(crs, "to_epsg"):
        return crs.to_epsg()
    m = _EPSG_RE.search(str(crs))
    return int(m.group(1)) if m else None


def _expected_epsg(expected: str) -> int:
    m = _EPSG_RE.match(expected.strip())
    if not m:
        raise ValueError(f"expected must be 'EPSG:NNNNN', got {expected!r}")
    return int(m.group(1))


def assert_crs(
    obj: Any,
    *,
    expected: str = ANALYSIS_CRS,
    name: str = "",
) -> None:
    """
    Raise ValueError if the CRS of *obj* does not match *expected*.

    Parameters
    ----------
    obj : GeoDataFrame, rasterio DatasetReader, or Path-like
        An object with a ``.crs`` attribute, or a path to a spatial file.
    expected : str
        Expected CRS as ``'EPSG:NNNNN'``.  Default: EPSG:25830 (analysis CRS).
    name : str
        Optional label used in error messages.
    """
    exp_code = _expected_epsg(expected)
    label = f"'{name}' " if name else ""

    if isinstance(obj, (str, Path)):
        path = Path(obj)
        suffix = path.suffix.lower()
        if suffix in {".gpkg", ".geojson", ".shp", ".json"}:
            import geopandas as gpd
            crs = gpd.read_file(str(path)).crs
        elif suffix in {".tif", ".tiff"}:
            import rasterio
            with rasterio.open(path) as src:
                crs = src.crs
        else:
            raise ValueError(
                f"Unsupported file type {path.suffix!r} for CRS check. "
                "Pass a GeoDataFrame or rasterio dataset directly."
            )
    elif hasattr(obj, "crs"):
        crs = obj.crs
    else:
        raise TypeError(f"Cannot extract CRS from {type(obj).__name__}.")

    if crs is None:
        raise ValueError(f"CRS is undefined for {label}{obj!r}.")

    actual = _epsg_code(crs)
    if actual != exp_code:
        raise ValueError(
            f"CRS mismatch for {label}: expected EPSG:{exp_code}, "
            f"got EPSG:{actual} (raw: {crs!r})."
        )


# ── Geometry validity ──────────────────────────────────────────────────────────


def check_geometry_validity(gdf: Any) -> list[str]:
    """
    Return identifiers of geometries that are None, empty, or geometrically
    invalid (self-intersecting polygons, etc.).

    Parameters
    ----------
    gdf : GeoDataFrame

    Returns
    -------
    list[str]
        ``huerto_id`` values (or row indices as strings) for invalid features.
        Empty list means all geometries pass.
    """
    id_col = next(
        (c for c in ("huerto_id", "unit_id", "id") if c in gdf.columns),
        None,
    )
    invalid: list[str] = []
    for i, row in gdf.iterrows():
        geom = row.geometry
        uid = str(row[id_col]) if id_col else str(i)
        if geom is None or geom.is_empty or not geom.is_valid:
            invalid.append(uid)
    return invalid


# ── Schema conformance ─────────────────────────────────────────────────────────


def validate_indicator_schema(
    df: pd.DataFrame,
    code: str,
    *,
    strict: bool = False,
) -> list[str]:
    """
    Check that an indicator DataFrame has the expected columns and value ranges.

    Uses ``pandera`` for richer schema validation when available; falls back to
    manual column and range checks otherwise.

    Parameters
    ----------
    df : pd.DataFrame
        The loaded indicator parquet.
    code : str
        Indicator code: 'IVP' | 'IEH' | 'IET' | 'IEP'.
    strict : bool
        When True, also verify that ``value``, ``value_normalized``, and
        ``uncertainty`` are within [0, 1], and that IEP ``status`` values are
        from the allowed set.

    Returns
    -------
    list[str]
        Validation error messages.  Empty list → schema is conformant.
    """
    code = code.upper()
    errors: list[str] = []

    required = _INDICATOR_REQUIRED_COLS.get(code)
    if required is None:
        return [
            f"Unknown indicator code: {code!r}. "
            f"Expected one of {list(_INDICATOR_REQUIRED_COLS)}."
        ]

    missing_cols = [c for c in required if c not in df.columns]
    if missing_cols:
        errors.append(f"Missing required columns for {code}: {missing_cols}.")

    if "period" in df.columns:
        bad = df["period"].dropna()
        bad = bad[~bad.astype(str).str.match(r"^\d{4}-\d{2}$")]
        if not bad.empty:
            errors.append(
                f"Non-YYYY-MM period values found: {bad.unique().tolist()[:5]}."
            )

    if strict:
        for col in ("value", "value_normalized", "uncertainty"):
            if col in df.columns:
                sub = df[col].dropna()
                out_of_range = sub[(sub < 0.0) | (sub > 1.0)]
                if not out_of_range.empty:
                    errors.append(
                        f"Column '{col}' has {len(out_of_range)} value(s) outside "
                        f"[0, 1] (range: [{sub.min():.4f}, {sub.max():.4f}])."
                    )

        if code == "IEP" and "status" in df.columns:
            bad_statuses = set(df["status"].dropna().unique()) - _VALID_IEP_STATUSES
            if bad_statuses:
                errors.append(
                    f"Invalid IEP status values: {sorted(bad_statuses)}. "
                    f"Expected subset of {sorted(_VALID_IEP_STATUSES)}."
                )

    # Best-effort pandera validation (dev dependency — may not be installed)
    try:
        import pandera as pa  # noqa: PLC0415
        _validate_with_pandera(df, errors)
    except ImportError:
        pass
    except Exception as exc:
        errors.append(f"pandera validation error: {exc}")

    return errors


def _validate_with_pandera(df: pd.DataFrame, errors: list[str]) -> None:
    """Append pandera schema failures to *errors* (best-effort)."""
    import pandera as pa  # noqa: PLC0415

    common_cols: dict[str, pa.Column] = {
        "unit_id": pa.Column(str, nullable=False),
        "period":  pa.Column(str, pa.Check.str_matches(r"^\d{4}-\d{2}$"), nullable=False),
        "value":              pa.Column(float, nullable=True),
        "value_normalized":   pa.Column(
            float, pa.Check.in_range(0.0, 1.0), nullable=True
        ),
        "uncertainty": pa.Column(
            float, pa.Check.in_range(0.0, 1.0), nullable=True
        ),
        "is_reliable": pa.Column(bool, nullable=True),
    }
    schema = pa.DataFrameSchema(common_cols, coerce=True, strict=False)
    try:
        schema.validate(df)
    except pa.errors.SchemaError as exc:
        errors.append(f"pandera: {exc}")


# ── Missing-data report ────────────────────────────────────────────────────────


def missing_data_report(
    indicators_dir: Path,
    *,
    codes: list[str] | None = None,
    expected_periods: list[str] | None = None,
    expected_units: list[str] | None = None,
) -> dict[str, Any]:
    """
    Report which (code, period) parquet files and (code, period, unit_id) rows
    are absent from the indicator outputs directory.

    Parameters
    ----------
    indicators_dir : Path
        ``data/outputs/indicators/`` directory.
    codes : list[str] | None
        Indicator codes to check.  Defaults to all four composites.
    expected_periods : list[str] | None
        YYYY-MM periods to check.  If None, uses all periods found on disk.
    expected_units : list[str] | None
        Expected ``unit_id`` values.  If None, per-unit coverage is skipped.

    Returns
    -------
    dict with keys
        ``missing_files``   — ``[{"code": ..., "period": ...}, ...]``
        ``available_files`` — ``[{"code": ..., "period": ...}, ...]``
        ``missing_units``   — ``[{"code": ..., "period": ..., "unit_id": ...}, ...]``
                              (empty when *expected_units* is None)
    """
    codes = [c.upper() for c in (codes or ["IVP", "IEH", "IET", "IEP"])]

    on_disk: dict[str, set[str]] = {c: set() for c in codes}
    if indicators_dir.is_dir():
        for f in indicators_dir.iterdir():
            m = _PARQUET_RE.match(f.name)
            if m and m.group("code") in on_disk:
                on_disk[m.group("code")].add(m.group("period"))

    all_periods: list[str] = expected_periods or sorted(
        {p for c in codes for p in on_disk[c]}
    )

    missing_files: list[dict[str, str]] = []
    available_files: list[dict[str, str]] = []
    missing_units: list[dict[str, str]] = []

    for code in codes:
        for period in all_periods:
            entry: dict[str, str] = {"code": code, "period": period}
            if period in on_disk[code]:
                available_files.append(entry)
                if expected_units:
                    path = indicators_dir / f"{code}_{period}_huertos.parquet"
                    try:
                        found = set(
                            pd.read_parquet(path, columns=["unit_id"])["unit_id"].astype(str)
                        )
                        for uid in expected_units:
                            if uid not in found:
                                missing_units.append(
                                    {"code": code, "period": period, "unit_id": uid}
                                )
                    except Exception:
                        logger.warning(
                            "Cannot read %s for unit-coverage check.", path.name
                        )
            else:
                missing_files.append(entry)

    return {
        "missing_files": missing_files,
        "available_files": available_files,
        "missing_units": missing_units,
    }
