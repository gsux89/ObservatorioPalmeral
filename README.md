# Observatorio del Palmeral de Elche

**Status: prototype — no production data, no stable API**

A modular, open-source Earth Observation platform to monitor the vegetation health,
drought stress, urban heat, and heritage integrity of the
[Palmeral de Elche](https://whc.unesco.org/en/list/930) — a UNESCO World Heritage
palm grove in Elche, Spain.

> This is a **decision-support tool**, not a certified measurement system.
> All indicators are estimates derived from satellite imagery and carry inherent
> uncertainty due to sensor calibration, atmospheric correction, and spatial resolution.
> Outputs must not be used as ground truth without field validation.

---

## What it does

Monthly, the platform:
1. Pulls Sentinel-2 and Landsat scenes covering the Palmeral from public STAC catalogues.
2. Computes per-*huerto* (plot) indicators: NDVI (vegetation), NDWI (drought stress), LST (heat anomaly).
3. Writes precomputed summaries to flat files.
4. Serves those files through a lightweight read-only API.
5. Displays them on a public web dashboard with a map, time-series charts, and plain-language summaries.

---

## Architecture

```
[EO Sources] → [data/raw] → [Processing (Python)] → [data/processed]
                                                            ↓
                                                    [data/outputs]
                                                            ↓
                                                    [FastAPI (read-only)]
                                                            ↓
                                                    [Web dashboard (MapLibre)]
```

See [`docs/architecture/system-architecture.md`](docs/architecture/system-architecture.md)
for the full diagram and layer descriptions.

Key design decisions: [`docs/architecture/decisions.md`](docs/architecture/decisions.md)

---

## Repository layout

```
observatorio-palmeral/
├── palmeral/               # Python package
│   ├── ingest/             # EO scene download (STAC + optional GEE)
│   ├── process/            # Cloud mask, clip, reproject, composite
│   ├── indicators/         # Per-huerto NDVI, NDWI, LST computation
│   ├── api/                # FastAPI read-only server
│   ├── bulletin/           # Monthly HTML bulletin generator
│   └── utils/              # Shared helpers (CRS, IO, config, paths)
├── data/
│   ├── raw/                # Immutable EO scenes (gitignored)
│   ├── interim/            # Processing intermediates (gitignored)
│   ├── processed/          # Canonical indicator outputs (gitignored)
│   └── outputs/            # API-ready GeoJSON/JSON (gitignored)
├── config/
│   └── config.yaml         # Central configuration
├── frontend/               # Vite/React dashboard
├── docs/
│   ├── product/            # MVP scope, user types, module definitions
│   └── architecture/       # System design, data architecture, ADRs
└── tests/
```

---

## Run locally with Docker

The fastest way to get the full stack running — no Python or Node setup required.

### Prerequisites

- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (or Docker Engine 24+ with Compose v2)
- `make` (pre-installed on macOS and most Linux distros)

### Steps

```bash
# 1. Clone the repository
git clone https://github.com/YOUR_ORG/observatorio-palmeral-elche.git
cd observatorio-palmeral-elche

# 2. Create the environment file
cp .env.example .env

# 3. Set a secret admin token (required)
#    Generate one and paste it as PALMERAL_ADMIN_TOKEN in .env:
python -c "import secrets; print(secrets.token_hex(32))"

# 4. Build images and start services
make up

# 5. Open the dashboard
open http://localhost:3000
```

The first `make up` takes a few minutes while Docker compiles the geospatial
dependencies. Subsequent starts are fast (images are cached).

### What runs

| Service     | URL                          | Description                         |
|-------------|------------------------------|-------------------------------------|
| Frontend    | http://localhost:3000        | React dashboard (nginx)             |
| API (proxy) | http://localhost:3000/api/   | Proxied through nginx → backend     |
| API docs    | http://localhost:3000/docs   | Swagger UI                          |
| API health  | http://localhost:3000/health | Health + data-freshness endpoint    |

The backend port 8000 is not exposed directly. Uncomment the `ports:` block in
`docker-compose.yml` for direct access during debugging.

### Useful commands

```bash
make logs       # follow logs for all services
make down       # stop and remove containers (data is preserved)
make restart    # restart without rebuilding
make build      # force-rebuild images (e.g. after dependency changes)

docker compose ps               # check container status
docker compose exec backend sh  # shell into the backend container
```

### Data volume

The `data/` directory is mounted into the backend container at `/app/data`.
Place precomputed indicator Parquet files in `data/outputs/indicators/` so the
API can serve them. The observations SQLite database is written to
`data/outputs/observations/observations.db` and persists across restarts.

### Required environment variables

| Variable               | Required | Description                                              |
|------------------------|----------|----------------------------------------------------------|
| `PALMERAL_ADMIN_TOKEN` | Yes      | Secret token for the admin moderation endpoint           |
| `PALMERAL_FRONTEND_PORT` | No     | Host port for the dashboard (default: `3000`)            |
| `PALMERAL_CORS_ALLOW_ORIGINS` | No | CORS origins (default: `["*"]`; restrict in production) |

### External credentials (pipeline only)

The following are **not** needed to run the read-only API and dashboard.
They are only required when running the monthly EO data-acquisition pipeline.

| Credential         | How to configure                                                  |
|--------------------|-------------------------------------------------------------------|
| Google Earth Engine | Run `earthengine authenticate` on the host; mount `~/.config/earthengine/` into the pipeline container |
| Copernicus CDS (ERA5) | Create `~/.cdsapirc` (see [CDS docs](https://cds.climate.copernicus.eu/api-how-to)) |
| AEMET API key      | Set `AEMET_API_KEY` in `.env`                                     |

Never commit credentials to the repository.

---

## Run without Docker

### 1. Install Python dependencies

```bash
# Requires Python 3.11+.  GDAL must be installed on your system.
# macOS:  brew install gdal
# Ubuntu: sudo apt-get install libgdal-dev gdal-bin libgeos-dev libproj-dev

python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

# Optional extras
pip install -e ".[gee]"   # Google Earth Engine
pip install -e ".[era5]"  # ERA5 climate data via CDS
```

### 2. Configure

```bash
# Set required environment variables
export PALMERAL_ADMIN_TOKEN="$(python -c 'import secrets; print(secrets.token_hex(32))')"

# Optional: point to a data directory other than the repo root
# export PALMERAL_DATA_ROOT=/path/to/data-root
```

### 3. Start the API backend

```bash
palmeral-api
# → http://localhost:8000
# → http://localhost:8000/docs  (Swagger UI)
```

### 4. Start the frontend dev server

```bash
cd frontend
cp .env.example .env    # leave VITE_API_BASE_URL empty to use the Vite proxy
npm install
npm run dev
# → http://localhost:5173
```

The Vite dev server proxies `/api` and `/health` to `http://localhost:8000`
automatically.

### 5. Run tests

```bash
make test           # full pytest suite
make test-fast      # unit tests only (fast, no network)
make lint           # ruff lint check
make validate-cfg   # check indicator weight sums
```

---

## Data sources

| Data | Source | Licence |
|---|---|---|
| Sentinel-2 L2A | [Element84 Earth Search](https://earth-search.aws.element84.com/v1) (STAC) | Copernicus open data |
| Landsat Collection 2 | [Microsoft Planetary Computer](https://planetarycomputer.microsoft.com/) (STAC) | USGS public domain |
| Huerto boundaries | Ajuntament d'Elx / UNESCO management plan | TBD — verify before redistribution |
| ERA5 precipitation | [Copernicus CDS](https://cds.climate.copernicus.eu/) | Copernicus open data |

---

## Documentation

| Guide | Audience |
|-------|---------|
| [docs/user-guide.md](docs/user-guide.md) | Citizens, technicians, heritage managers — reading the map, interpreting alerts, submitting observations |
| [docs/developer-guide.md](docs/developer-guide.md) | Developers — setup, pipeline, API, tests, bulletin, common problems |
| [docs/deployment.md](docs/deployment.md) | Operators — GitHub Pages, Fly.io/Render, local Docker |
| [docs/methodology/README.md](docs/methodology/README.md) | Methodology — data acquisition, formulas, alert logic |
| [docs/indicators/README.md](docs/indicators/README.md) | Indicators — IVP, IEH, IET, IEP definitions with exact weights |
| [docs/limitations.md](docs/limitations.md) | Limitations — what the platform cannot reliably detect |
| [docs/README.md](docs/README.md) | Full documentation index |

---

## Contributing

This is a solo prototype. Issues and suggestions welcome via GitHub Issues.
See [`docs/product/mvp.md`](docs/product/mvp.md) for current scope.

---

## Licence

Source code: [EUPL-1.2](https://spdx.org/licenses/EUPL-1.2.html)
Data outputs: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) (where applicable and verified)
