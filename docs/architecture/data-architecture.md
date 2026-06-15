# Data Architecture — Observatorio del Palmeral de Elche

> Conventions for how data is stored, named, projected, and versioned. Consistency here prevents silent errors.

---

## Folder structure

```
data/
├── raw/                  # Immutable inputs. Never edited after download.
│   ├── sentinel2/        # Sentinel-2 scenes or COG files, by date
│   ├── landsat/          # Landsat 8/9 scenes
│   └── ancillary/        # Huerto polygons, admin boundaries, baselines
│
├── interim/              # Intermediate files produced during processing.
│   ├── masked/           # Cloud-masked, clipped to AOI
│   └── reprojected/      # Warped to analysis CRS (EPSG:25830)
│   # These are reproducible from raw — safe to delete to save space.
│
├── processed/            # Canonical indicator outputs. One file per indicator per period.
│   ├── ndvi/             # ndvi_2024-06.gpkg, ndvi_2024-07.gpkg, …
│   ├── ndwi/
│   ├── lst/
│   └── timeseries/       # Long-format Parquet tables spanning all months
│
└── outputs/              # API-ready artifacts. Regenerated from processed/.
    ├── geojson/          # huertos_latest.geojson, huertos_YYYY-MM.geojson
    ├── json/             # Per-huerto JSON: {id}.json with full time-series
    └── meta/             # coverage.json, freshness.json
```

**Key rule:** data flows in one direction only — `raw` → `interim` → `processed` → `outputs`. No script writes back to an earlier layer.

---

## Storage formats

| Layer | Format | Why |
|---|---|---|
| raw rasters | **COG** (Cloud-Optimised GeoTIFF) | Efficient partial reads; compatible with STAC; standard for EO |
| interim rasters | GeoTIFF (standard) | Intermediate files; not optimised, discardable |
| processed indicators (geometry) | **GeoPackage (.gpkg)** | Single-file, OGC standard, GDAL native, no shapefile limits |
| processed indicators (tabular) | **Parquet** | Columnar, fast for time-series queries, pandas/geopandas native |
| API outputs (vector) | **GeoJSON** | Web-native; MapLibre-compatible; human-readable |
| API outputs (tabular) | **JSON** | Per-huerto detail pages; simple to consume in frontend |

---

## CRS policy

| Context | CRS | EPSG |
|---|---|---|
| Analysis (processing layer) | ETRS89 / UTM zone 30N | **EPSG:25830** |
| Storage of canonical indicators | EPSG:25830 | — |
| Web / API outputs | WGS 84 geographic | **EPSG:4326** |

**Rule:** all spatial analysis (area calculations, zonal statistics, reprojection) happens in EPSG:25830. All files written to `data/outputs/` are reprojected to EPSG:4326 before serialisation. Never mix CRS within a processing step.

**Why EPSG:25830:** the Palmeral is in the Iberian Peninsula; UTM zone 30N is the national standard (used by IGN and Ajuntament d'Elx cartography), minimises metric distortion for small-area analysis.

---

## File naming convention

```
{indicator}_{YYYY-MM}[_{version}].{ext}

Examples:
  ndvi_2024-06.gpkg
  lst_2024-07_v2.gpkg        # version suffix when reprocessed
  huertos_2024-06.geojson
  timeseries_ndvi.parquet    # full history, no date suffix
```

- Dates are ISO 8601, always year-month (no ambiguity between locales).
- Version suffix (`_v2`) only when a file replaces an earlier one in the same month due to reprocessing.

---

## Data lifecycle: git vs gitignore vs external

| Data | Location | Versioned? |
|---|---|---|
| Raw EO scenes (rasters) | `data/raw/` | **gitignored** — too large; re-downloadable from source |
| Interim files | `data/interim/` | **gitignored** — reproducible from raw |
| Processed indicators | `data/processed/` | **gitignored** in main repo; archived externally (see below) |
| API output GeoJSON/JSON | `data/outputs/` | **gitignored** — generated; small enough to regenerate |
| Huerto polygon layer | `data/raw/ancillary/` | **versioned in git** if licence allows; otherwise symlink to external |
| Processing scripts | `processing/` | **versioned in git** |
| Configuration (thresholds, AOI) | `config/` | **versioned in git** |
| Metadata / data quality logs | `data/outputs/meta/` | **versioned in git** — these are small and audit-relevant |

**External archive:** processed outputs are uploaded monthly to an object store (Backblaze B2 or equivalent S3-compatible) using a simple upload script. This is the authoritative historical record. Local copies are considered disposable.

---

## Data quality tracking

Each monthly run produces a `meta/coverage_{YYYY-MM}.json` recording:
- Number of huertos with valid data
- Cloud cover percentage per scene used
- Number of scenes composited
- Any indicators flagged as unreliable (e.g. < 3 valid pixels in a huerto)

This file is the paper trail for users who ask "why is this month missing?" It is committed to git.

---

## Later

- DVC or similar for versioning large files and tracking lineage.
- Formal data catalogue (STAC-compatible) for the processed outputs.
- PostGIS for indicator storage once concurrent query load justifies it.
