# Developer Guide

Setup, pipeline execution, API development, testing, bulletin generation,
and deployment for the Observatorio del Palmeral de Elche.

---

## Table of contents

1. [Prerequisites](#1-prerequisites)
2. [Local environment setup](#2-local-environment-setup)
3. [Configuration](#3-configuration)
4. [Data directory layout](#4-data-directory-layout)
5. [Running the pipeline end-to-end](#5-running-the-pipeline-end-to-end)
6. [Running the API and frontend](#6-running-the-api-and-frontend)
7. [Generating the monthly bulletin](#7-generating-the-monthly-bulletin)
8. [Static export (GitHub Pages)](#8-static-export-github-pages)
9. [Reproducibility and run manifests](#9-reproducibility-and-run-manifests)
10. [Running tests](#10-running-tests)
11. [Code style](#11-code-style)
12. [API development](#12-api-development)
13. [Adding a new indicator](#13-adding-a-new-indicator)
14. [Citizen observations — admin review](#14-citizen-observations--admin-review)
15. [Deployment options](#15-deployment-options)
16. [Common problems](#16-common-problems)

---

## 1. Prerequisites

### System dependencies

| Dependency | Minimum | Install |
|-----------|---------|---------|
| Python | 3.11 | python.org/downloads |
| GDAL | 3.6 | see below |
| Node.js | 20 | nodejs.org (frontend only) |
| Git | 2.40 | git-scm.com |
| Docker + Compose v2 | 24 | docker.com (Docker path only) |

**GDAL** is required by `geopandas`, `rasterio`, and `rasterstats`.

```bash
# macOS
brew install gdal

# Ubuntu / Debian
sudo apt-get install gdal-bin libgdal-dev libgeos-dev libproj-dev \
                     libspatialindex-dev python3-dev build-essential
```

### External accounts (optional, pipeline only)

| Service | Used for | Required? |
|---------|---------|----------|
| Copernicus CDS | ERA5-Land precipitation and soil moisture | For IEH climate component |
| Google Earth Engine | Alternative EO backend | No — STAC is default |
| AEMET | Spanish weather station data | No — deferred |

The read-only API and dashboard run without any of these accounts; they are
only needed when running the monthly ingest pipeline.

---

## 2. Local environment setup

### Clone and install

```bash
git clone https://github.com/gsux89/ObservatorioPalmeral.git
cd ObservatorioPalmeral

# Create virtual environment
python3.11 -m venv .venv
source .venv/bin/activate     # Windows: .venv\Scripts\activate

# Install package + dev dependencies
pip install -e ".[dev]"
```

With `uv` (faster):
```bash
pip install uv
uv venv --python 3.11
source .venv/bin/activate
uv pip install -e ".[dev]"
```

### Optional extras

```bash
# ERA5 climate data (CDS API)
pip install -e ".[era5]"
# Then create ~/.cdsapirc:
# url: https://cds.climate.copernicus.eu/api/v2
# key: YOUR_CDS_UID:YOUR_CDS_API_KEY

# Google Earth Engine (alternative EO backend)
pip install -e ".[gee]"
earthengine authenticate    # follow the browser prompt
```

Never commit `~/.cdsapirc` or GEE credentials to the repository.

### Frontend setup

```bash
cd frontend
npm install
```

---

## 3. Configuration

### `config/config.yaml`

Central pipeline configuration.  All paths are relative to the project root.
Edit this file before running the pipeline.

Key sections:

```yaml
aoi:
  # Bounding box in EPSG:4326 (lon_min, lat_min, lon_max, lat_max)
  bbox: [-0.720, 38.255, -0.670, 38.280]
  # Path to huerto polygon layer (GeoPackage, EPSG:25830)
  # CRITICAL: must be obtained from Ajuntament d'Elx — see docs/data-sources/README.md
  boundary_file: data/raw/ancillary/huertos_palmeral.gpkg

sources:
  use_stac: true    # Primary: public STAC catalogues
  use_gee:  false   # Optional: Google Earth Engine
  stac:
    endpoint: "https://earth-search.aws.element84.com/v1"
    max_cloud_cover: 70   # reject scenes with >70% cloud at scene level

compositing:
  method: "median"         # median | mean
  min_valid_scenes: 1

dates:
  start: "2019-01"
  end: "current"           # "current" = most recently completed calendar month

climate:
  baseline_start: 1991
  baseline_end:   2020
  default_precip_source: "era5land"    # era5land | chirps | aemet
  default_sm_source:     "era5land"    # era5land | smap | smos
```

### `config/indicators.yaml`

Weights, thresholds, and alert triggers.  All values sourced here — nothing
is hardcoded in Python.  See `docs/indicators/README.md` for the full
parameter reference.

Validate that all weights sum to 1.0 after any edit:
```bash
make validate-cfg
# or: python -m palmeral.indicators._formula --validate
```

### Environment variables (API)

All `PALMERAL_`-prefixed variables are read at startup.  Use a `.env` file
in development:

```bash
cp .env.example .env
# Edit .env:
PALMERAL_ADMIN_TOKEN="$(python -c 'import secrets; print(secrets.token_hex(32))')"
# PALMERAL_DATA_ROOT=/path/to/data-root   # default: project root
# PALMERAL_CORS_ALLOW_ORIGINS='["https://your-domain.com"]'
# PALMERAL_HOST=0.0.0.0
# PALMERAL_PORT=8000
```

| Variable | Default | Description |
|----------|---------|-------------|
| `PALMERAL_ADMIN_TOKEN` | `""` | **Required in production.** Secret for the observation moderation endpoint. |
| `PALMERAL_DATA_ROOT` | project root | Absolute path that contains `data/` and `config/`. |
| `PALMERAL_HOST` | `0.0.0.0` | Uvicorn bind address. |
| `PALMERAL_PORT` | `8000` | Uvicorn listen port. |
| `PALMERAL_CORS_ALLOW_ORIGINS` | `["*"]` | JSON list of allowed CORS origins. Restrict in production. |

---

## 4. Data directory layout

```
data/
├── raw/                              # Downloaded EO scenes (gitignored, GBs per month)
│   ├── sentinel2/YYYY-MM/            # COG windows clipped to AOI
│   ├── landsat/YYYY-MM/
│   ├── era5land/                     # NetCDF climate files
│   └── ancillary/
│       └── huertos_palmeral.gpkg     # ⚠ CRITICAL — not included, obtain from Ajuntament d'Elx
│
├── interim/                          # (reserved for multi-step intermediates)
│
├── processed/                        # Per-product monthly outputs (gitignored)
│   ├── ndvi/ndvi_s2_monthly_YYYY-MM_composite.{tif,json}
│   ├── ndmi/ndmi_s2_monthly_YYYY-MM_composite.{tif,json}
│   ├── ndre/ndre_s2_monthly_YYYY-MM_composite.{tif,json}
│   ├── lst/lst_l89_monthly_YYYY-MM_composite.{tif,json}
│   ├── precip/precip_era5land_monthly_YYYY-MM_composite.tif
│   ├── sm/sm_era5land_monthly_YYYY-MM_composite.tif
│   ├── timeseries/                   # Long-format Parquet accumulation files
│   │   ├── timeseries_ndvi_s2_monthly_huerto.parquet
│   │   ├── timeseries_lst_l89_monthly_huerto.parquet
│   │   └── timeseries_precip_era5land_monthly_aoi.parquet
│   └── spatial_units.gpkg            # All reference layers (palmeral.process.spatial_units)
│
└── outputs/                          # API-ready final outputs (gitignored)
    ├── indicators/                   # IVP/IEH/IET/IEP per period
    │   ├── IVP_YYYY-MM_huertos.gpkg
    │   ├── IVP_YYYY-MM_huertos.parquet
    │   └── ...                       # same pattern for IEH, IET, IEP
    ├── alerts/                       # Alert tables per period
    │   ├── alerts_YYYY-MM.{csv,gpkg,geojson}
    │   └── priority_zones_YYYY-MM.csv
    └── observations/
        └── observations.db           # SQLite citizen observation store
```

**Naming convention:** `{variable}_{source}_{cadence}_{YYYY-MM}_{level}.{ext}`
See `docs/data-sources/naming-conventions.md` for full specification.

---

## 5. Running the pipeline end-to-end

### Step 1 — obtain the huerto boundary layer

The pipeline requires `data/raw/ancillary/huertos_palmeral.gpkg`.  This file
is not included in the repository.  Contact `urbanisme@elx.es` or the UNESCO
site manager to obtain the PEPPA GIS layer.  Without it, every pipeline step
fails at the huerto-join stage.

### Step 2 — ingest EO data

```bash
# Sentinel-2 — downloads composite COGs for all spectral indices
palmeral-ingest-s2 --start 2024-06 --end 2024-06

# Landsat 8/9 LST
palmeral-ingest-lst --start 2024-06 --end 2024-06

# ERA5-Land precipitation + soil moisture (requires ~/.cdsapirc)
palmeral-ingest-climate --start 2024-06 --end 2024-06

# CHIRPS precipitation (no auth — alternative to ERA5-Land)
palmeral-ingest-climate --start 2024-06 --end 2024-06 --precip-source chirps
```

Each command writes COG + JSON sidecar files to `data/processed/`.

### Step 3 — compute spectral sub-indicators

```bash
palmeral-ndvi --period 2024-06    # NDVI per huerto (IVP input)
palmeral-ndwi --period 2024-06    # McFeeters NDWI standalone layer
palmeral-lst  --period 2024-06    # LST anomaly per huerto (IET input)
```

### Step 4 — compute composite indicators

Each composite indicator reads its inputs from `data/processed/` and writes
to `data/outputs/indicators/`.

```bash
# Run in order — each step can depend on the previous
palmeral-vitality      --period 2024-06   # IVP (reads NDVI + NDMI COGs)
palmeral-water-stress  --period 2024-06   # IEH (reads NDMI + NDRE + climate TS)
palmeral-thermal-stress --period 2024-06  # IET (reads LST COG + LST time-series)
palmeral-composite     --period 2024-06   # IEP (reads IVP + IEH + IET Parquets)
```

To process a range of months:
```bash
palmeral-vitality --start 2024-01 --end 2024-12
```

### Step 5 — generate alerts

```bash
palmeral-alerts --period 2024-06 --summary
```

`--summary` prints a compact operator-readable table.  Output files:
`data/outputs/alerts/alerts_2024-06.{csv,gpkg,geojson}` and
`priority_zones_2024-06.csv`.

### Step 6 — verify outputs

```bash
# Validate indicator schema + check for missing units
python -c "
from palmeral.utils.validation import missing_data_report
from pathlib import Path
report = missing_data_report(
    Path('data/outputs/indicators'),
    expected_periods=['2024-06'],
)
print(report)
"
```

### Monthly automation

Run on the 5th of each month (scenes have a ~2–4 day processing delay):

```cron
# crontab -e
0 2 5 * * /srv/palmeral/.venv/bin/bash -c "
  cd /srv/palmeral && \
  PERIOD=\$(date -d 'last month' +%%Y-%%m) && \
  palmeral-ingest-s2 --start \$PERIOD --end \$PERIOD && \
  palmeral-ingest-lst --start \$PERIOD --end \$PERIOD && \
  palmeral-ingest-climate --start \$PERIOD --end \$PERIOD && \
  palmeral-vitality --period \$PERIOD && \
  palmeral-water-stress --period \$PERIOD && \
  palmeral-thermal-stress --period \$PERIOD && \
  palmeral-composite --period \$PERIOD && \
  palmeral-alerts --period \$PERIOD && \
  palmeral-bulletin --period \$PERIOD
" >> /var/log/palmeral/pipeline.log 2>&1
```

---

## 6. Running the API and frontend

### Docker (recommended for full-stack)

```bash
cp .env.example .env
# Set PALMERAL_ADMIN_TOKEN in .env
make up
```

| URL | Service |
|-----|---------|
| http://localhost:3000 | React dashboard |
| http://localhost:3000/api/ | API (proxied through nginx) |
| http://localhost:3000/docs | Swagger UI |
| http://localhost:3000/health | Health endpoint |

```bash
make logs     # follow logs
make down     # stop (data persists)
make restart  # restart without rebuild
make build    # force-rebuild images
```

### Without Docker

**Backend:**
```bash
source .venv/bin/activate
export PALMERAL_ADMIN_TOKEN="$(python -c 'import secrets; print(secrets.token_hex(32))')"
palmeral-api
# → http://localhost:8000
# → http://localhost:8000/docs
```

Or with auto-reload during development:
```bash
uvicorn palmeral.api.app:app --reload --host 0.0.0.0 --port 8000
```

**Frontend dev server:**
```bash
cd frontend
cp .env.example .env    # leave VITE_API_BASE_URL empty to use the Vite proxy
npm run dev
# → http://localhost:5173
```

The Vite dev server proxies `/api` and `/health` to `http://localhost:8000`.

**Frontend production build:**
```bash
cd frontend
npm run build    # outputs to frontend/dist/
npm run preview  # serve the production build locally
```

---

## 7. Generating the monthly bulletin

The bulletin is a Markdown report with maps, time-series charts, and a
priority-zones table.

```bash
# Generate the bulletin for a specific month
palmeral-bulletin --period 2024-06

# Specify output directory
palmeral-bulletin --period 2024-06 --output-dir /srv/palmeral/bulletins/

# Convert to PDF (requires pandoc + a PDF engine, e.g. wkhtmltopdf)
palmeral-bulletin --period 2024-06
pandoc data/outputs/bulletin_2024-06.md \
       -o data/outputs/bulletin_2024-06.pdf \
       --pdf-engine=wkhtmltopdf
```

The bulletin requires the following files to already exist for the period:
- `data/outputs/indicators/IVP_YYYY-MM_huertos.parquet`
- `data/outputs/indicators/IEH_YYYY-MM_huertos.parquet`
- `data/outputs/indicators/IET_YYYY-MM_huertos.parquet`
- `data/outputs/indicators/IEP_YYYY-MM_huertos.parquet`
- `data/outputs/alerts/priority_zones_YYYY-MM.csv`

Run the full pipeline (steps 2–5 above) before generating the bulletin.

---

## 8. Static export (GitHub Pages)

To deploy the dashboard without a live backend, export all indicator data
as static JSON files that the frontend reads directly.

```bash
# 1. Export all data/outputs/** → frontend/public/data/
python scripts/export_static.py

# Options:
python scripts/export_static.py --data-root /custom/path
python scripts/export_static.py --out-dir frontend/public/data
python scripts/export_static.py --dry-run   # print what would be written
python scripts/export_static.py --log-level DEBUG

# 2. Build frontend in static mode
cd frontend
VITE_STATIC_MODE=true npm run build

# 3. Preview locally
npm run preview   # http://localhost:4173

# 4. Deploy to GitHub Pages (automated via CI)
# See .github/workflows/pages.yml — triggers on push to main
```

In static mode:
- The frontend reads pre-exported JSON files from `/data/*.json` instead of
  calling the API.
- Citizen observation submission is disabled (a notice is shown instead).
- The Swagger docs and alerts CSV download link are hidden.

See `docs/deployment.md` — Option A for the full GitHub Pages setup guide.

---

## 9. Reproducibility and run manifests

Every COG produced by the ingest pipeline is accompanied by a JSON sidecar
at the same path with `.json` extension.  The sidecar records:

```json
{
  "period": "2024-06",
  "variable": "ndvi",
  "source": "sentinel2-l2a",
  "stac_endpoint": "https://earth-search.aws.element84.com/v1",
  "scene_ids": ["S2A_MSIL2A_20240601...", "S2B_MSIL2A_20240615..."],
  "n_scenes": 4,
  "valid_pixel_fraction": 0.87,
  "cloud_cover_threshold": 70,
  "compositing_method": "median",
  "crs": "EPSG:25830",
  "computed_at": "2024-07-05T02:14:33Z",
  "software_version": "0.1.0"
}
```

To reproduce a month's output from scratch:

1. Read the sidecar to identify which scene IDs were used.
2. Verify those scenes are still available in the STAC catalogue (they are
   publicly archived and will not disappear).
3. Re-run the ingest step with `--start YYYY-MM --end YYYY-MM` — STAC
   queries are deterministic for a fixed period and scene-level cloud-cover
   threshold.
4. Re-run the indicator and composite steps in order.

**Indicator Parquets** also store `computed_at`, `weights_applied`, and the
indicator code so the exact formula parameters used are embedded in the output.

**Config versioning:** `config/indicators.yaml` carries a `version` field.
If you change weights or thresholds, increment the version and add a change
log entry in `docs/indicators/README.md`.  Re-run affected months to keep
outputs consistent with the configuration.

---

## 10. Running tests

```bash
# Full suite (181 tests, < 10 s, no network access needed)
make test
# or: python -m pytest

# Unit tests only (fastest)
make test-fast
# or: python -m pytest tests/unit/ -x

# With coverage report
make test-cov
# or: python -m pytest --cov=palmeral --cov-report=term-missing

# API tests only
python -m pytest tests/api/ -v

# Specific test file
python -m pytest tests/unit/test_formula.py -v
```

### Suite structure

```
tests/
├── conftest.py              # shared fixtures (rasters, GDFs, API client)
├── fixtures/
│   └── huertos_3.geojson   # 3-polygon development fixture (EPSG:4326)
├── unit/
│   ├── test_formula.py     # clip_01, normalize_*, validate_weights, compute_uncertainty
│   ├── test_composite.py   # IEP _score_row, _classify_status
│   └── test_zonal.py       # zonal_stats_from_cog (in-memory GeoTIFF)
├── api/
│   ├── test_health.py      # GET /health, indicator scan
│   └── test_observations.py # full CRUD + map-layer + admin PATCH lifecycle
└── test_validation.py       # palmeral.utils.validation module
```

### Key fixtures

| Fixture | Scope | Description |
|---------|-------|-------------|
| `huertos_gdf` | session | Three 33 m polygons in EPSG:25830 |
| `tiny_cog` | function | 8×8 float32 GeoTIFF, column-index values |
| `all_nodata_cog` | function | 4×4 GeoTIFF, all pixels = −9999 |
| `indicator_parquet` | function | IVP/IEH/IET/IEP for 3 units × 2 periods |
| `api_client` | function | FastAPI TestClient with tmp data root |

### Writing tests

- **Pure functions** → `tests/unit/`.  Use `pytest.approx` for floats;
  compute expected values from the formula documentation.
- **API endpoints** → `tests/api/`.  Use the `api_client` fixture.
- **Do not mock the SQLite database** — use an in-memory file via `tmp_path`.
  Mocking hides real schema and constraint behaviour.
- **Do not call live EO APIs** — use synthetic fixtures.  Mark network tests
  with `@pytest.mark.network` and exclude with `-m "not network"`.

---

## 11. Code style

```bash
# Lint (check only)
make lint
# or: python -m ruff check palmeral/ tests/

# Auto-fix + format
python -m ruff check --fix palmeral/ tests/
python -m ruff format palmeral/ tests/

# Type checking
python -m mypy palmeral/
```

Configuration in `pyproject.toml`: target Python 3.11, line length 100,
ruff rules `E F W I UP B SIM`.

Install pre-commit hooks to run ruff automatically on every commit:
```bash
pre-commit install
```

---

## 12. API development

### Endpoint overview

| Method | Path | Description |
|--------|------|-------------|
| GET | `/health` | Pipeline health + data-freshness check |
| GET | `/api/layers` | List all available spatial layers |
| GET | `/api/layers/{layer_id}` | Single layer metadata and download link |
| GET | `/api/layers/indicators/{code}/{period}` | Per-huerto GeoJSON for one indicator/period |
| GET | `/api/indicators` | Tabular records (queryable by code + period) |
| GET | `/api/timeseries` | Time-series for one huerto + indicator |
| GET | `/api/alerts` | Alerts for a period |
| GET | `/api/observations` | Citizen observations (filterable by status) |
| GET | `/api/observations/map-layer` | GeoJSON layer of validated observations |
| POST | `/api/observations` | Submit a citizen observation |
| PATCH | `/api/observations/{id}` | Admin: update observation status (requires X-Admin-Token) |
| GET | `/api/downloads/alerts/{period}/priority_zones` | Download priority-zones CSV |

### Starting a dev server

```bash
uvicorn palmeral.api.app:app --reload --host 0.0.0.0 --port 8000
```

- Swagger UI: http://localhost:8000/docs
- ReDoc: http://localhost:8000/redoc

### Adding a new endpoint

1. Add the response schema to `palmeral/api/schemas.py`.
2. Add a data-access method to `Repository` in `palmeral/api/repository.py`.
3. Register the route in `palmeral/api/app.py` inside `_register_routes()`.
4. Write a test in `tests/api/`.

### Dependency injection pattern

Route handlers receive their dependencies via FastAPI injection:

```python
from fastapi import Request, Depends
from palmeral.api.repository import Repository, get_repo

@router.get("/api/example")
async def example(request: Request, repo: Repository = Depends(get_repo)):
    ...
```

`get_repo` uses `request: Request` (from `fastapi`, not `typing.Any`) so
FastAPI injects the HTTP request object rather than treating it as a query
parameter.  Using `Any` instead of `Request` causes 422 errors on all endpoints.

### Testing API endpoints

```bash
# Submit a citizen observation
curl -X POST http://localhost:8000/api/observations \
  -H "Content-Type: application/json" \
  -d '{"lat": 38.2699, "lon": -0.7024, "category": "damage",
       "description": "Fronds yellowing on north side."}'

# Approve the observation (replace <obs-id>)
curl -X PATCH http://localhost:8000/api/observations/<obs-id> \
  -H "X-Admin-Token: $PALMERAL_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"status": "validated"}'

# Time-series for a huerto
curl "http://localhost:8000/api/timeseries?unit_id=HRT-0001&indicator_code=IVP"
```

---

## 13. Adding a new indicator

1. **Define the code** in `IndicatorCode` enum (`palmeral/schemas.py`).

2. **Create the module** at `palmeral/indicators/my_indicator.py`:
   - Accept `--period YYYY-MM` and optionally `--start/--end` as CLI arguments.
   - Read inputs from `data/processed/` or existing indicator Parquets.
   - Write `MY_CODE_{period}_huertos.{parquet,gpkg}` to `data/outputs/indicators/`.
   - Follow the `IndicatorRecord` column schema from `palmeral/schemas.py`.
   - Use the scoring primitives in `palmeral/indicators/_formula.py`.

3. **Register the entry point** in `pyproject.toml`:
   ```toml
   [project.scripts]
   palmeral-my-indicator = "palmeral.indicators.my_indicator:main"
   ```

4. **Add weights and thresholds** to `config/indicators.yaml` under a new
   top-level key.  Run `make validate-cfg` to confirm weights sum to 1.0.

5. **Update the composite** (`palmeral/indicators/composite.py`) if the new
   indicator feeds into IEP — adjust weights and the `_score_row` function.

6. **Document** the formula in `docs/indicators/README.md` and add a change
   log entry.

7. **Write tests** under `tests/unit/` and/or `tests/api/`.

---

## 14. Citizen observations — admin review

Submissions arrive with `status = "pending"` and are invisible on the public
map until moderated.

### Status lifecycle

```
pending → validated → linked
   └─────→ rejected
```

| Status | Meaning |
|--------|---------|
| `pending` | Freshly submitted; not yet reviewed |
| `validated` | Confirmed genuine; visible on the public map |
| `linked` | Validated and associated with a specific huerto |
| `rejected` | Spam, duplicate, or out-of-area |

### Setting up the admin token

```bash
# Generate once; store in .env
python -c "import secrets; print(secrets.token_hex(32))"
# PALMERAL_ADMIN_TOKEN=<result> in .env
```

> **Security note:** the `X-Admin-Token` shared-secret mechanism is a
> temporary stub.  For multi-moderator or production deployments, replace it
> with JWT / OAuth2.  See the TODO comment in `palmeral/api/app.py`.

### Admin API calls

```bash
# List pending observations
curl "http://localhost:8000/api/observations?status=pending"

# Validate
curl -X PATCH http://localhost:8000/api/observations/<id> \
  -H "X-Admin-Token: $PALMERAL_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"status": "validated"}'

# Link to a huerto
curl -X PATCH http://localhost:8000/api/observations/<id> \
  -H "X-Admin-Token: $PALMERAL_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"status": "linked", "huerto_id": "HRT-0042"}'

# Reject
curl -X PATCH http://localhost:8000/api/observations/<id> \
  -H "X-Admin-Token: $PALMERAL_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"status": "rejected", "rejection_reason": "Duplicate of obs-abc."}'
```

---

## 15. Deployment options

Three paths are available; see **`docs/deployment.md`** for the full guide
including platform-specific instructions, cost estimates, and the complete
environment-variable reference.

| Option | Cost | Write features | Setup |
|--------|------|---------------|-------|
| GitHub Pages (static) | Free | No | ~10 min |
| Fly.io / Render / VPS | ~€5–20/mo | Yes | ~30–60 min |
| Local Docker | Hardware only | Yes | ~15 min |

Quick start for each:

```bash
# Option A — GitHub Pages
# Enable Pages in repo settings (Source: GitHub Actions), push to main
git push origin main

# Option B — Fly.io
fly launch --no-deploy
fly volumes create palmeral_data --size 10
fly secrets set PALMERAL_ADMIN_TOKEN="$(python -c 'import secrets; print(secrets.token_hex(32))')"
fly deploy

# Option C — Local Docker
cp .env.example .env  # set PALMERAL_ADMIN_TOKEN
make up               # http://localhost:3000
```

---

## 16. Common problems

### GDAL installation fails or `import rasterio` crashes

**Symptom:** `ImportError: libgdal.so.32: cannot open shared object file`
or `GDAL version mismatch`.

**Fix (Ubuntu/Debian):**
```bash
sudo apt-get install gdal-bin libgdal-dev libgeos-dev libproj-dev
# Then reinstall rasterio against the system GDAL:
pip install --no-binary rasterio rasterio
# Check versions match:
python -c "import rasterio; print(rasterio.__gdal_version__)"
gdal-config --version
```

**Fix (macOS):**
```bash
brew install gdal
pip install --no-binary rasterio rasterio
```

**In Docker:** the provided `Dockerfile` installs GDAL system libs in the
builder stage and copies only the shared libraries to the runtime stage.
If you see GDAL errors in Docker, rebuild with `make build`.

---

### CRS errors — `CRSError: Invalid projection` or wrong-projection outputs

**Symptom:** huerto polygons appear in the wrong location on the map, or
`pyproj.exceptions.CRSError`.

**Cause:** the huerto polygon file is not in EPSG:25830, or a COG was
written without a CRS.

**Fix:**
```bash
# Check CRS of the huerto file
python -c "import geopandas as gpd; gdf = gpd.read_file('data/raw/ancillary/huertos_palmeral.gpkg'); print(gdf.crs)"

# Reproject if needed
ogr2ogr -t_srs EPSG:25830 huertos_25830.gpkg huertos_original.gpkg
```

The pipeline asserts EPSG:25830 at entry points via `palmeral.utils.validation.assert_crs`.
If the assertion fires, reproject your input layer.

---

### Empty composite — no output for a month

**Symptom:** `[2024-12] IVP skipped — no spectral inputs available` in the
log, or no Parquet written for a period.

**Causes and fixes:**

| Cause | Diagnostic | Fix |
|-------|-----------|-----|
| All scenes exceed cloud-cover threshold | Check STAC query logs; try `--config` with `max_cloud_cover: 90` | Increase threshold for that month only, note in run manifest |
| COG sidecar shows `valid_pixel_fraction < 0.10` | Read the `.json` sidecar next to the composite | Accept the gap; mark the period as "no data" |
| huerto file not found | Log shows `Huerto layer not found` | Obtain `huertos_palmeral.gpkg` and place at the configured path |
| Wrong `PALMERAL_DATA_ROOT` | Log shows file not found at unexpected path | Set `PALMERAL_DATA_ROOT` to the project root, not the `data/` subdirectory |

---

### Missing API key — CDS ERA5 fails

**Symptom:** `cdsapi.api.CDSAPIError: 401 Unauthorized` or
`FileNotFoundError: ~/.cdsapirc not found`.

**Fix:**
1. Create a free account at cds.climate.copernicus.eu.
2. Go to your profile → API key.
3. Create `~/.cdsapirc`:
   ```
   url: https://cds.climate.copernicus.eu/api/v2
   key: YOUR_UID:YOUR_API_KEY
   ```
4. Verify: `python -c "import cdsapi; c = cdsapi.Client(); print('OK')"`

If CDS is unavailable, use CHIRPS as an alternative for precipitation:
```bash
palmeral-ingest-climate --period 2024-06 --precip-source chirps
palmeral-water-stress   --period 2024-06 --precip-source chirps
```
Climate weight in IEH (`precip_anomaly + sm_anomaly = 0.50`) will be
redistributed to spectral components when climate data is absent.

---

### `is_reliable = False` for all huertos

**Symptom:** every huerto in the output has `is_reliable = False` and
high uncertainty.

**Causes:**

1. **Too few valid pixels:** if the AOI had heavy cloud cover and all
   composites were made from a single scene with partial coverage, many
   huertos will have `n_valid_pixels < min_valid_pixels` (5 for NDVI).
   This is expected for cloudy months.

2. **Anomaly component not yet available:** for the first 12 months of
   operation, the NDVI anomaly and LST temporal components are absent.
   IVP uncertainty rises from the missing anomaly weight (0.35 × 0.80 = 0.28).

3. **Baseline not computed:** if the ERA5-Land climate baseline (1991–2020)
   has fewer than 5 years of data for a given calendar month, the climate
   anomaly is `null`, raising IEH uncertainty.

For cases 2 and 3, no fix is needed — the system behaves as designed.
Wait for more data to accumulate.

---

### `PALMERAL_ADMIN_TOKEN` not set — 403 on PATCH

**Symptom:** `403 Forbidden` on `PATCH /api/observations/<id>`.

**Fix:** set `PALMERAL_ADMIN_TOKEN` in `.env` and restart:
```bash
echo "PALMERAL_ADMIN_TOKEN=$(python -c 'import secrets; print(secrets.token_hex(32))')" >> .env
make restart
```

---

### Frontend shows "No data available" or blank map

**Cause A (development):** backend not running.
```bash
palmeral-api    # ensure this is running on port 8000
```

**Cause B (static mode):** `VITE_STATIC_MODE=true` but no JSON files in
`frontend/public/data/`.
```bash
python scripts/export_static.py   # generate static JSON from outputs
```

**Cause C (wrong base path):** deploying to a GitHub Pages sub-path without
setting `VITE_BASE_PATH`.  The CI workflow sets this automatically.  For
manual builds: `VITE_BASE_PATH=/<repo-name>/ npm run build`.
