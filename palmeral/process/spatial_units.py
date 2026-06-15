"""
palmeral.process.spatial_units
==============================
Load, validate, and standardise the spatial reference layers used throughout
the Palmeral monitoring pipeline.  All outputs are written as named layers to
data/processed/spatial_units.gpkg, reprojected to EPSG:25830.

Layers produced
---------------
municipal_boundary  — Elche municipality polygon
unesco_area         — UNESCO-designated Palm Grove core zone
buffer_zone         — UNESCO buffer zone (may be absent or merged with core)
huertos             — Individual orchard polygons with stable huerto_id
parcels             — Cadastral parcels (optional; skipped if file absent)
analysis_grid       — Regular fishnet grid clipped to AOI, with grid_id

Design notes
------------
* Every load_* function returns a GeoDataFrame matching the layer schema even
  when the source file is missing — it just returns an empty GDF and logs a
  warning with the expected file path and a suggested download source.
* No geometries are fabricated.  An empty GDF is not the same as a wrong one.
* Processing never writes back to data/raw/ or data/interim/.

CLI
---
    python -m palmeral.process.spatial_units [--cell-size 100] [--layer all]
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import yaml
from pyproj import Transformer
from shapely.geometry import box
from shapely.ops import unary_union
from shapely.validation import make_valid

# ── Logging ───────────────────────────────────────────────────────────────────

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    level=logging.INFO,
    stream=sys.stdout,
)
logger = logging.getLogger(__name__)

# ── Constants ─────────────────────────────────────────────────────────────────

CRS_ANALYSIS = "EPSG:25830"
CRS_WEB = "EPSG:4326"
DEFAULT_CELL_SIZE_M = 100

# Project root is three levels above this file:
#   palmeral/process/spatial_units.py → palmeral/process → palmeral → project root
_ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = _ROOT / "data" / "raw"
ANCILLARY_DIR = RAW_DIR / "ancillary"
PROCESSED_DIR = _ROOT / "data" / "processed"
OUTPUT_GPKG = PROCESSED_DIR / "spatial_units.gpkg"
CONFIG_FILE = _ROOT / "config" / "config.yaml"

_GEO_EXTENSIONS = (".gpkg", ".geojson", ".json", ".shp")

# ── Config ────────────────────────────────────────────────────────────────────

def _load_config() -> dict[str, Any]:
    """Load config/config.yaml; return empty dict and warn on failure."""
    if not CONFIG_FILE.exists():
        logger.warning("config.yaml not found at %s; using built-in defaults.", CONFIG_FILE)
        return {}
    with CONFIG_FILE.open() as fh:
        return yaml.safe_load(fh) or {}


def _config_bbox() -> tuple[float, float, float, float] | None:
    """Return the AOI bbox from config as (lon_min, lat_min, lon_max, lat_max) or None."""
    cfg = _load_config()
    bbox = cfg.get("aoi", {}).get("bbox")
    if bbox and len(bbox) == 4:
        return tuple(bbox)  # type: ignore[return-value]
    return None


def _bbox_25830(bbox_4326: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    """Convert a WGS-84 bbox to EPSG:25830 (x_min, y_min, x_max, y_max)."""
    tf = Transformer.from_crs(CRS_WEB, CRS_ANALYSIS, always_xy=True)
    x_min, y_min = tf.transform(bbox_4326[0], bbox_4326[1])
    x_max, y_max = tf.transform(bbox_4326[2], bbox_4326[3])
    return x_min, y_min, x_max, y_max

# ── Schema helpers ────────────────────────────────────────────────────────────

def _empty_gdf(schema: dict[str, str]) -> gpd.GeoDataFrame:
    """Return an empty GeoDataFrame with the given dtype schema and analysis CRS."""
    import pandas as pd

    series = {col: pd.Series(dtype=dtype) for col, dtype in schema.items()}
    return gpd.GeoDataFrame(series, geometry=gpd.GeoSeries(dtype="geometry"), crs=CRS_ANALYSIS)


def _validate_reproject(gdf: gpd.GeoDataFrame, label: str) -> gpd.GeoDataFrame:
    """
    Repair invalid geometries, drop empties/nulls, and reproject to CRS_ANALYSIS.

    Returns the cleaned GeoDataFrame.  If the input is empty, returns it unchanged.
    """
    if gdf.empty:
        return gdf

    gdf = gdf.copy()

    # Repair invalid geometries in-place
    invalid_mask = ~gdf.geometry.is_valid
    if invalid_mask.any():
        n = int(invalid_mask.sum())
        logger.warning("%s: repairing %d invalid geometry/geometries.", label, n)
        gdf.loc[invalid_mask, "geometry"] = gdf.loc[invalid_mask, "geometry"].map(make_valid)

    # Drop nulls and empty geometries
    bad_mask = gdf.geometry.isna() | gdf.geometry.is_empty
    if bad_mask.any():
        logger.warning("%s: dropping %d null/empty geometry row(s).", label, int(bad_mask.sum()))
        gdf = gdf[~bad_mask]

    if gdf.empty:
        return gdf

    # Reproject
    if gdf.crs is None:
        logger.warning("%s: source CRS unknown; assuming EPSG:4326.", label)
        gdf = gdf.set_crs(CRS_WEB)
    if gdf.crs.to_epsg() != 25830:
        gdf = gdf.to_crs(CRS_ANALYSIS)

    return gdf.reset_index(drop=True)


def _rename_first_match(
    gdf: gpd.GeoDataFrame, candidates: list[str], target: str
) -> gpd.GeoDataFrame:
    """Rename the first column whose name appears in *candidates* to *target*."""
    for col in candidates:
        if col in gdf.columns:
            return gdf.rename(columns={col: target})
    return gdf


def _add_area_m2(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Append area_m2 computed from the geometry in the current CRS (must be metric)."""
    gdf = gdf.copy()
    gdf["area_m2"] = gdf.geometry.area.round(2)
    return gdf

# ── File discovery ────────────────────────────────────────────────────────────

def _find_file(stems: list[str], directory: Path) -> Path | None:
    """
    Search *directory* for a file matching any of *stems* with any recognised
    geospatial extension.  Returns the first match or None.
    """
    if not directory.exists():
        return None
    for stem in stems:
        for ext in _GEO_EXTENSIONS:
            candidate = directory / f"{stem}{ext}"
            if candidate.exists():
                return candidate
    return None


def _read_file(path: Path, label: str) -> gpd.GeoDataFrame | None:
    """Read a vector file; return None and log an error on failure."""
    try:
        return gpd.read_file(path)
    except Exception as exc:
        logger.error("%s: could not read %s — %s", label, path, exc)
        return None

# ── Layer loaders ─────────────────────────────────────────────────────────────

def load_municipal_boundary() -> gpd.GeoDataFrame:
    """
    Load the Elche municipal boundary polygon.

    Expected file (any extension)
    ------------------------------
    data/raw/ancillary/elche_municipio.{gpkg,geojson,shp}

    Suggested sources
    -----------------
    * IGN Centro de Descargas — "Límites municipales" (municipios_etrs89_recintos.zip)
      https://centrodedescargas.cnig.es/CentroDescargas/
      Filter by INE municipality code 03065 (Elche/Elx).
    * Alternatively: CartoCiudad municipal boundaries (IGN open data, CC-BY 4.0).

    Returns
    -------
    GeoDataFrame
        Columns: boundary_id (str), name (str), area_m2 (float64), geometry
        CRS: EPSG:25830
    """
    SCHEMA = {"boundary_id": "str", "name": "str", "area_m2": "float64"}
    LAYER = "municipal_boundary"

    path = _find_file(
        ["elche_municipio", "municipio_elche", "elche", "limite_municipal"],
        ANCILLARY_DIR,
    )
    if path is None:
        logger.warning(
            "%s: file not found in %s. "
            "Download 'municipios_etrs89_recintos.zip' from IGN Centro de Descargas "
            "(https://centrodedescargas.cnig.es/CentroDescargas/) and place the "
            "Elche polygon as data/raw/ancillary/elche_municipio.gpkg.",
            LAYER, ANCILLARY_DIR,
        )
        return _empty_gdf(SCHEMA)

    logger.info("%s: loading from %s", LAYER, path)
    gdf = _read_file(path, LAYER)
    if gdf is None:
        return _empty_gdf(SCHEMA)

    gdf = _validate_reproject(gdf, LAYER)
    if gdf.empty:
        return _empty_gdf(SCHEMA)

    # Standardise columns
    gdf = _rename_first_match(
        gdf,
        ["NAMEUNIT", "NOMBRE", "nombre", "name", "municipio", "MUNICIPIO", "nom_muni"],
        "name",
    )
    if "name" not in gdf.columns:
        gdf["name"] = "Elche / Elx"

    if len(gdf) > 1:
        logger.info("%s: dissolving %d features into one.", LAYER, len(gdf))
        first_name = str(gdf["name"].iloc[0])
        gdf = gdf.dissolve().reset_index(drop=True)
        gdf["name"] = first_name

    gdf["boundary_id"] = "ELCHE"
    gdf = _add_area_m2(gdf)

    return gdf[["boundary_id", "name", "area_m2", "geometry"]].copy()


def load_unesco_area() -> gpd.GeoDataFrame:
    """
    Load the UNESCO-designated Palmeral core zone polygon.

    Expected file (any extension)
    ------------------------------
    data/raw/ancillary/palmeral_unesco_core.{gpkg,geojson,shp}

    Suggested sources
    -----------------
    * UNESCO World Heritage GIS data portal — site #930 (Palmeral de Elche)
      https://whc.unesco.org/en/list/930/
    * Ajuntament d'Elx open data or Plan Especial de Protección del Palmeral.
    * MITERD (Ministerio para la Transición Ecológica) heritage GIS layers.

    Returns
    -------
    GeoDataFrame
        Columns: area_id (str), name (str), area_m2 (float64), geometry
        CRS: EPSG:25830
    """
    SCHEMA = {"area_id": "str", "name": "str", "area_m2": "float64"}
    LAYER = "unesco_area"

    path = _find_file(
        ["palmeral_unesco_core", "palmeral_core", "zona_nucleo", "core_zone", "unesco_core"],
        ANCILLARY_DIR,
    )
    if path is None:
        logger.warning(
            "%s: file not found in %s. "
            "Obtain the UNESCO core zone boundary from the Palmeral de Elche management "
            "plan or the UNESCO World Heritage GIS portal (site #930). Save as "
            "data/raw/ancillary/palmeral_unesco_core.gpkg.",
            LAYER, ANCILLARY_DIR,
        )
        return _empty_gdf(SCHEMA)

    logger.info("%s: loading from %s", LAYER, path)
    gdf = _read_file(path, LAYER)
    if gdf is None:
        return _empty_gdf(SCHEMA)

    gdf = _validate_reproject(gdf, LAYER)
    if gdf.empty:
        return _empty_gdf(SCHEMA)

    gdf = _rename_first_match(
        gdf,
        ["name", "nombre", "NOMBRE", "nom", "zona", "site_name"],
        "name",
    )
    if "name" not in gdf.columns:
        gdf["name"] = "Palmeral de Elche — Zona núcleo UNESCO"

    if len(gdf) > 1:
        logger.info("%s: dissolving %d features into one.", LAYER, len(gdf))
        first_name = str(gdf["name"].iloc[0])
        gdf = gdf.dissolve().reset_index(drop=True)
        gdf["name"] = first_name

    gdf["area_id"] = "UNESCO_CORE"
    gdf = _add_area_m2(gdf)

    return gdf[["area_id", "name", "area_m2", "geometry"]].copy()


def load_buffer_zone() -> gpd.GeoDataFrame:
    """
    Load the UNESCO buffer zone polygon (surrounding the core zone).

    This layer is optional — the buffer zone is sometimes absent from GIS
    datasets or merged with the core zone in a single file.  If the file is
    not found, an empty GDF is returned without raising an error.

    Expected file (any extension)
    ------------------------------
    data/raw/ancillary/palmeral_unesco_buffer.{gpkg,geojson,shp}

    Suggested sources
    -----------------
    * Same sources as unesco_area (management plan / UNESCO GIS / Ajuntament).
    * The buffer boundary may need to be digitised from the UNESCO nomination
      dossier (available as PDF from the WHC website).

    Returns
    -------
    GeoDataFrame
        Columns: zone_id (str), name (str), area_m2 (float64), geometry
        CRS: EPSG:25830
    """
    SCHEMA = {"zone_id": "str", "name": "str", "area_m2": "float64"}
    LAYER = "buffer_zone"

    path = _find_file(
        ["palmeral_unesco_buffer", "buffer_zone", "zona_tampón", "zona_tampon", "buffer"],
        ANCILLARY_DIR,
    )
    if path is None:
        logger.warning(
            "%s: file not found in %s (optional layer). "
            "If a separate buffer zone boundary is available, save it as "
            "data/raw/ancillary/palmeral_unesco_buffer.gpkg.",
            LAYER, ANCILLARY_DIR,
        )
        return _empty_gdf(SCHEMA)

    logger.info("%s: loading from %s", LAYER, path)
    gdf = _read_file(path, LAYER)
    if gdf is None:
        return _empty_gdf(SCHEMA)

    gdf = _validate_reproject(gdf, LAYER)
    if gdf.empty:
        return _empty_gdf(SCHEMA)

    gdf = _rename_first_match(
        gdf,
        ["name", "nombre", "NOMBRE", "zona", "zone_name"],
        "name",
    )
    if "name" not in gdf.columns:
        gdf["name"] = "Palmeral de Elche — Zona tampón UNESCO"

    if len(gdf) > 1:
        logger.info("%s: dissolving %d features into one.", LAYER, len(gdf))
        first_name = str(gdf["name"].iloc[0])
        gdf = gdf.dissolve().reset_index(drop=True)
        gdf["name"] = first_name

    gdf["zone_id"] = "UNESCO_BUFFER"
    gdf = _add_area_m2(gdf)

    return gdf[["zone_id", "name", "area_m2", "geometry"]].copy()


def load_huertos() -> gpd.GeoDataFrame:
    """
    Load the individual huerto (orchard) polygons and assign a stable huerto_id.

    The huerto_id is the primary foreign key used across all indicator tables.
    If the source file provides an ID column, it is preserved; otherwise
    sequential integer IDs are generated and a warning is issued (sequential IDs
    are not stable across re-runs if the source file changes).

    Expected file (any extension)
    ------------------------------
    data/raw/ancillary/huertos_palmeral.{gpkg,geojson,shp}

    Suggested sources
    -----------------
    * Ajuntament d'Elx — Oficina de Gestió Urbanística / Patrimoni.
      Contact: urbanisme@elx.es or the UNESCO site manager.
    * Plan Especial de Protección del Palmeral (PEPPA) — GIS annexes.
    * If unavailable, the SIGPAC agricultural parcel registry may contain
      orchard boundaries in Elche (https://sigpac.mapa.gob.es/).

    Returns
    -------
    GeoDataFrame
        Columns: huerto_id (str), name (str), area_m2 (float64), geometry
        CRS: EPSG:25830
    """
    SCHEMA = {"huerto_id": "str", "name": "str", "area_m2": "float64"}
    LAYER = "huertos"

    path = _find_file(
        ["huertos_palmeral", "huertos", "huertas_palmeral", "huertas", "orchards"],
        ANCILLARY_DIR,
    )
    if path is None:
        logger.warning(
            "%s: file not found in %s. "
            "This is the most critical input layer. Obtain the huerto polygon layer "
            "from the Ajuntament d'Elx (urbanisme@elx.es) or from the Plan Especial "
            "de Protección del Palmeral (PEPPA). Save as "
            "data/raw/ancillary/huertos_palmeral.gpkg.",
            LAYER, ANCILLARY_DIR,
        )
        return _empty_gdf(SCHEMA)

    logger.info("%s: loading from %s", LAYER, path)
    gdf = _read_file(path, LAYER)
    if gdf is None:
        return _empty_gdf(SCHEMA)

    gdf = _validate_reproject(gdf, LAYER)
    if gdf.empty:
        return _empty_gdf(SCHEMA)

    # Attempt to find an existing stable ID column
    id_candidates = [
        "huerto_id", "id_huerto", "HUERTO_ID", "codigo", "CODIGO",
        "id_finca", "num_huerto", "id", "ID", "FID",
    ]
    id_col_found = next((c for c in id_candidates if c in gdf.columns), None)

    if id_col_found:
        logger.info("%s: using '%s' as huerto_id.", LAYER, id_col_found)
        gdf = gdf.rename(columns={id_col_found: "huerto_id"})
        gdf["huerto_id"] = gdf["huerto_id"].astype(str).str.strip()
    else:
        logger.warning(
            "%s: no ID column found among %s. "
            "Generating sequential IDs (HRT-0001, HRT-0002, …). "
            "These IDs are NOT stable if the source file changes — supply a "
            "stable identifier column if possible.",
            LAYER, id_candidates,
        )
        gdf["huerto_id"] = [f"HRT-{i + 1:04d}" for i in range(len(gdf))]

    # Optional name column
    gdf = _rename_first_match(
        gdf, ["nombre", "NOMBRE", "name", "huerto", "denominacion"], "name"
    )
    if "name" not in gdf.columns:
        gdf["name"] = ""

    gdf = _add_area_m2(gdf)

    # Warn about suspiciously small huertos (< 100 m² is likely a digitising error)
    tiny = gdf["area_m2"] < 100
    if tiny.any():
        logger.warning(
            "%s: %d huerto(s) have area < 100 m² — check for digitising errors "
            "(huerto_ids: %s).",
            LAYER, int(tiny.sum()), list(gdf.loc[tiny, "huerto_id"]),
        )

    return gdf[["huerto_id", "name", "area_m2", "geometry"]].copy()


def load_parcels() -> gpd.GeoDataFrame:
    """
    Load cadastral parcel polygons (optional layer).

    Parcels are not required for indicator computation.  They are included as a
    reference layer for cross-checking with administrative records.  If the file
    is absent, an empty GDF is returned at INFO level (not WARNING).

    Expected file (any extension)
    ------------------------------
    data/raw/ancillary/parcelas_catastro.{gpkg,geojson,shp}

    Suggested sources
    -----------------
    * Sede Electrónica del Catastro — INSPIRE GML download
      https://www.sedecatastro.gob.es/  → Descargas → INSPIRE → CadastralParcel
      Municipality code: 03065 (Elche). Licence: open, non-commercial.
    * The INSPIRE GML can be converted to GeoPackage with:
          ogr2ogr -f GPKG parcelas_catastro.gpkg CP.CadastralParcel.gml

    Returns
    -------
    GeoDataFrame
        Columns: parcel_id (str), area_m2 (float64), geometry
        CRS: EPSG:25830
    """
    SCHEMA = {"parcel_id": "str", "area_m2": "float64"}
    LAYER = "parcels"

    path = _find_file(
        ["parcelas_catastro", "parcelas", "catastro", "cadastral_parcels"],
        ANCILLARY_DIR,
    )
    if path is None:
        logger.info(
            "%s: file not found in %s (optional layer). "
            "Download INSPIRE GML from https://www.sedecatastro.gob.es/ "
            "(municipality 03065) and save as "
            "data/raw/ancillary/parcelas_catastro.gpkg.",
            LAYER, ANCILLARY_DIR,
        )
        return _empty_gdf(SCHEMA)

    logger.info("%s: loading from %s", LAYER, path)
    gdf = _read_file(path, LAYER)
    if gdf is None:
        return _empty_gdf(SCHEMA)

    gdf = _validate_reproject(gdf, LAYER)
    if gdf.empty:
        return _empty_gdf(SCHEMA)

    # Catastro INSPIRE uses 'localId' or 'inspireId.localId'; direct downloads use 'REFCAT'
    gdf = _rename_first_match(
        gdf,
        ["localId", "inspireId.localId", "REFCAT", "refcat", "parcel_id", "id", "ID"],
        "parcel_id",
    )
    if "parcel_id" not in gdf.columns:
        logger.warning("%s: no parcel ID column found; generating sequential IDs.", LAYER)
        gdf["parcel_id"] = [f"PAR-{i + 1:06d}" for i in range(len(gdf))]

    gdf["parcel_id"] = gdf["parcel_id"].astype(str).str.strip()
    gdf = _add_area_m2(gdf)

    return gdf[["parcel_id", "area_m2", "geometry"]].copy()


def generate_analysis_grid(
    clip_geometry=None,
    cell_size_m: int = DEFAULT_CELL_SIZE_M,
) -> gpd.GeoDataFrame:
    """
    Generate a regular fishnet grid clipped to the AOI.

    The grid is built over the bounding box of *clip_geometry* (if provided) or
    over the AOI bbox from config/config.yaml, then intersected with
    *clip_geometry* so only cells that overlap the AOI are kept.

    Cell IDs are formatted as ``{row:04d}_{col:04d}`` (zero-padded) so they
    sort correctly and are stable as long as the cell size and origin do not
    change.

    Parameters
    ----------
    clip_geometry : shapely geometry or None
        AOI geometry in EPSG:25830 to clip the grid.  If None, the grid covers
        the full config bbox (no clipping beyond the bounding box).
    cell_size_m : int
        Grid cell side length in metres.  Default: 100 m.

    Returns
    -------
    GeoDataFrame
        Columns: grid_id (str), row (int32), col (int32), area_m2 (float64),
                 geometry (Polygon, may be irregular at AOI edges)
        CRS: EPSG:25830
    """
    SCHEMA = {"grid_id": "str", "row": "int32", "col": "int32", "area_m2": "float64"}
    LAYER = "analysis_grid"

    # Determine grid extent
    if clip_geometry is not None:
        minx, miny, maxx, maxy = clip_geometry.bounds
    else:
        bbox_4326 = _config_bbox()
        if bbox_4326 is None:
            logger.error(
                "%s: no clip geometry provided and no bbox in config. "
                "Cannot generate grid.",
                LAYER,
            )
            return _empty_gdf(SCHEMA)
        minx, miny, maxx, maxy = _bbox_25830(bbox_4326)
        logger.info("%s: no clip geometry; using config bbox.", LAYER)

    # Snap origin to a round multiple of cell_size so grids are reproducible
    # regardless of the exact AOI shape.
    origin_x = np.floor(minx / cell_size_m) * cell_size_m
    origin_y = np.floor(miny / cell_size_m) * cell_size_m

    xs = np.arange(origin_x, maxx + cell_size_m, cell_size_m)
    ys = np.arange(origin_y, maxy + cell_size_m, cell_size_m)

    logger.info(
        "%s: building %d × %d grid (cell size %d m) …",
        LAYER, len(xs), len(ys), cell_size_m,
    )

    rows_list: list[int] = []
    cols_list: list[int] = []
    geoms: list = []

    for i, y in enumerate(ys):
        for j, x in enumerate(xs):
            cell = box(x, y, x + cell_size_m, y + cell_size_m)
            if clip_geometry is not None:
                clipped = cell.intersection(clip_geometry)
                if clipped.is_empty:
                    continue
                geoms.append(clipped)
            else:
                geoms.append(cell)
            rows_list.append(i)
            cols_list.append(j)

    if not geoms:
        logger.warning("%s: grid is empty after clipping — check clip geometry.", LAYER)
        return _empty_gdf(SCHEMA)

    rows_arr = np.array(rows_list, dtype=np.int32)
    cols_arr = np.array(cols_list, dtype=np.int32)
    grid_ids = [f"{r:04d}_{c:04d}" for r, c in zip(rows_arr, cols_arr)]

    gdf = gpd.GeoDataFrame(
        {
            "grid_id": grid_ids,
            "row": rows_arr,
            "col": cols_arr,
        },
        geometry=geoms,
        crs=CRS_ANALYSIS,
    )
    gdf = _add_area_m2(gdf)

    logger.info("%s: generated %d cells.", LAYER, len(gdf))
    return gdf[["grid_id", "row", "col", "area_m2", "geometry"]].copy()

# ── Orchestration ─────────────────────────────────────────────────────────────

# Maps CLI layer names to loader callables (grid is handled separately)
_LOADERS: dict[str, Any] = {
    "municipal_boundary": load_municipal_boundary,
    "unesco_area": load_unesco_area,
    "buffer_zone": load_buffer_zone,
    "huertos": load_huertos,
    "parcels": load_parcels,
}


def build_all(cell_size_m: int = DEFAULT_CELL_SIZE_M, layers: list[str] | None = None) -> None:
    """
    Load all spatial unit layers, generate the analysis grid, and write them to
    data/processed/spatial_units.gpkg.

    Existing layers in the GeoPackage are overwritten.  Layers for which no
    source file is found are written as empty tables (schema only) so that
    downstream code can always open the GeoPackage and introspect available
    columns.

    Parameters
    ----------
    cell_size_m : int
        Analysis grid cell size in metres.
    layers : list[str] or None
        Subset of layer names to rebuild.  ``None`` rebuilds all layers.
    """
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

    target_loaders = {
        name: fn for name, fn in _LOADERS.items()
        if layers is None or name in layers
    }
    build_grid = layers is None or "analysis_grid" in layers

    loaded: dict[str, gpd.GeoDataFrame] = {}

    for name, fn in target_loaders.items():
        logger.info("=== Building layer: %s ===", name)
        gdf = fn()
        loaded[name] = gdf
        _write_layer(gdf, name)

    if build_grid:
        logger.info("=== Building layer: analysis_grid ===")
        # Use the UNESCO core as AOI clip if loaded and non-empty;
        # fall back to huertos union, then config bbox.
        clip_geom = None
        for candidate in ("unesco_area", "huertos", "municipal_boundary"):
            candidate_gdf = loaded.get(candidate) or _LOADERS.get(candidate, lambda: None)()
            if candidate_gdf is not None and not candidate_gdf.empty:
                clip_geom = unary_union(candidate_gdf.geometry)
                logger.info("analysis_grid: clipping to '%s' layer.", candidate)
                break

        grid = generate_analysis_grid(clip_geometry=clip_geom, cell_size_m=cell_size_m)
        _write_layer(grid, "analysis_grid")

    logger.info("All layers written to %s", OUTPUT_GPKG)


def _write_layer(gdf: gpd.GeoDataFrame, layer_name: str) -> None:
    """Write a GeoDataFrame as a named layer in the output GeoPackage."""
    n = len(gdf)
    if n == 0:
        logger.warning("Layer '%s': writing empty table (no source data).", layer_name)
    else:
        logger.info("Layer '%s': writing %d feature(s).", layer_name, n)

    gdf.to_file(OUTPUT_GPKG, layer=layer_name, driver="GPKG")

# ── CLI ───────────────────────────────────────────────────────────────────────

def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m palmeral.process.spatial_units",
        description="Build the spatial units GeoPackage for the Palmeral pipeline.",
    )
    parser.add_argument(
        "--cell-size",
        type=int,
        default=DEFAULT_CELL_SIZE_M,
        metavar="METRES",
        help=f"Analysis grid cell size in metres (default: {DEFAULT_CELL_SIZE_M}).",
    )
    parser.add_argument(
        "--layer",
        nargs="+",
        choices=list(_LOADERS.keys()) + ["analysis_grid", "all"],
        default=["all"],
        metavar="LAYER",
        help=(
            "Layer(s) to rebuild.  Use 'all' to rebuild every layer. "
            f"Available: {', '.join(list(_LOADERS.keys()) + ['analysis_grid'])}."
        ),
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Enable DEBUG-level logging.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    """CLI entry point: python -m palmeral.process.spatial_units [options]."""
    args = _parse_args(argv)

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)
        logger.setLevel(logging.DEBUG)

    layers = None if "all" in args.layer else args.layer

    logger.info(
        "Building spatial units | output: %s | cell size: %d m | layers: %s",
        OUTPUT_GPKG, args.cell_size, layers or "all",
    )
    build_all(cell_size_m=args.cell_size, layers=layers)


if __name__ == "__main__":
    main()
