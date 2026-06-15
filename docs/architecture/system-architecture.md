# System Architecture — Observatorio del Palmeral de Elche

> Design principle: heavy computation happens offline and in batch. The production system only serves precomputed artifacts. One developer can operate this.

---

## Guiding constraints

- **Local-first:** all processing can run on a laptop without a cloud account (using downloaded scenes); cloud EO access is an optimisation, not a dependency.
- **Open source where possible:** GDAL, Rasterio, GeoPandas, Xarray, FastAPI, MapLibre GL JS. Google Earth Engine is an optional accelerator, not a core dependency.
- **No compute on request:** the API never runs spatial analysis at query time. It reads precomputed files.
- **Cheap to host:** outputs are flat files; the API is stateless; the frontend can be fully static if needed.

---

## Data flow

```mermaid
flowchart TD
    A["EO Sources\n(Copernicus, STAC, GEE)"]
    B["data/raw/\nraw scenes / COGs"]
    C["Processing layer\n(Python scripts / notebooks)"]
    D["data/interim/\nmasked & reprojected"]
    E["data/processed/\nper-huerto indicators\n(Parquet + GeoPackage)"]
    F["data/outputs/\nAPI-ready artifacts\n(GeoJSON, JSON, PNG tiles)"]
    G["FastAPI backend\n(read-only, serves files)"]
    H["Web frontend\nMapLibre + charts"]
    I["End user\n(browser)"]

    A -->|"monthly batch pull"| B
    B --> C
    C --> D
    D --> C
    C --> E
    E --> F
    F -->|"startup / file watch"| G
    G -->|"JSON / GeoJSON"| H
    H --> I

    style C fill:#fffbe6,stroke:#999
    style G fill:#e6f4ff,stroke:#999
    style H fill:#e6ffe6,stroke:#999
```

**ASCII fallback (for environments without Mermaid):**

```
[EO Sources]
     |  monthly batch pull
     v
[data/raw]  ──>  [Processing layer (Python)]  ──>  [data/interim]
                          |
                          v
                  [data/processed]
                  (Parquet + GeoPackage)
                          |
                          v
                  [data/outputs]
                  (GeoJSON, JSON, PNG)
                          |
                    [FastAPI backend]
                    (read-only, static)
                          |
                    [Web frontend]
                    (MapLibre + charts)
                          |
                     [End user]
```

---

## Layers

### 1. EO Access layer

- Primary: STAC catalogue queries (Element84 / Microsoft Planetary Computer) using `pystac-client` + `odc-stac`.
- Optional accelerator: Google Earth Engine Python API for composite generation (requires a project account).
- Scenes are downloaded or streamed as Cloud-Optimised GeoTiffs (COG) and stored in `data/raw/`.
- This layer runs manually or on a monthly cron (local machine or cheap VPS).

### 2. Processing layer (Python)

- Scripts/notebooks in `processing/`. Each module (NDVI, LST, NDWI, …) is a standalone script with clear inputs and outputs.
- Key libraries: `rasterio`, `xarray`, `rioxarray`, `geopandas`, `rasterstats` (zonal statistics), `numpy`.
- Outputs are deterministic given the same inputs: re-running produces identical results.
- No orchestration framework in v1 — a `Makefile` or simple shell script sequences the steps.

### 3. Precomputed outputs store

- `data/processed/`: canonical indicator tables (GeoPackage for geometry-attached data, Parquet for tabular time-series).
- `data/outputs/`: API-ready artifacts generated from processed data — GeoJSON FeatureCollections, per-huerto JSON summaries, optional pre-rendered PNG chart images.
- Outputs are regenerated monthly. Old outputs are archived, not deleted.

### 4. FastAPI backend

- Thin read-only API. On startup, it loads the latest outputs into memory (or streams files directly).
- Endpoints: `/huertos` (GeoJSON FeatureCollection), `/huertos/{id}` (detail + time-series), `/indicators/latest` (summary table), `/meta` (data freshness, coverage stats).
- No database. No write endpoints. No authentication in v1.
- Deployed on a small VPS (2 GB RAM sufficient) or as a serverless function if outputs stay under size limits.

### 5. Web frontend

- Framework: plain HTML + JS, or a minimal Vite/Vue or Svelte app — decision deferred until API contract is stable.
- Map: **MapLibre GL JS** (open-source, no token required for self-hosted tiles).
- Charts: lightweight library (Chart.js or Observable Plot).
- The frontend is fully static-hostable; the API is the only server-side component.
- Mobile-responsive but not mobile-native.

---

## What runs where

| Step | Where | When |
|---|---|---|
| Scene download / EO pull | Local machine or VPS | Monthly (manual trigger in v1) |
| Indicator computation | Local machine or VPS | Monthly, after download |
| Output generation | Same machine | Monthly, after computation |
| API server | Small VPS or serverless | Always-on |
| Frontend | Static host (Netlify / GitHub Pages) | Always-on |

---

## Later (not v1)

- Automated monthly pipeline with a proper scheduler (Prefect, Airflow, or GitHub Actions).
- Tile server for raster outputs (Martin or pg_tileserv).
- Database backend (PostGIS) when query complexity or user volume justifies it.
- CDN for output files.
- Authentication and per-user data access.
