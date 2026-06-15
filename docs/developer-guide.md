# Developer Guide

A complete reference for setting up a local environment, running the EO
pipeline, developing the API, and deploying to a server.

---

## Prerequisites

### System dependencies

| Dependency | Minimum version | Install |
|---|---|---|
| Python | 3.11 | [python.org](https://www.python.org/downloads/) |
| GDAL | 3.6 | see below |
| Git | 2.40 | [git-scm.com](https://git-scm.com/) |

GDAL is required by `geopandas` and `rasterio`.

**macOS**:
```bash
brew install gdal
```

**Ubuntu / Debian**:
```bash
sudo apt install gdal-bin libgdal-dev python3-dev
```

### Accounts (optional)

| Service | Used for | Docs |
|---|---|---|
| Google Earth Engine | Fast cloud-side compositing (optional) | [earthengine.google.com](https://earthengine.google.com) |
| Copernicus CDS | ERA5 climate reanalysis (optional) | [cds.climate.copernicus.eu](https://cds.climate.copernicus.eu) |

---

## Local Environment Setup

### 1. Clone and install

Using `uv` (recommended — faster dependency resolution):
```bash
pip install uv
git clone <repo-url> observatorio-palmeral
cd observatorio-palmeral
uv venv --python 3.11
source .venv/bin/activate
uv pip install -e ".[dev]"
```

Or plain pip:
```bash
git clone <repo-url> observatorio-palmeral
cd observatorio-palmeral
python3.11 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### 2. Optional dependencies

```bash
# Google Earth Engine (requires earthengine authenticate)
pip install -e ".[gee]"
earthengine authenticate   # follow the browser prompt

# ERA5 climate data (requires a CDS account + ~/.cdsapirc)
pip install -e ".[era5]"
```

For ERA5, create `~/.cdsapirc`:
```
url: https://cds.climate.copernicus.eu/api/v2
key: YOUR_CDS_API_KEY
```

> **Security**: never commit `~/.cdsapirc`, `.env`, or any file containing
> API keys or GEE credentials.  Use environment variables or user-home config
> files instead.

---

## Configuration

### `config/config.yaml`

The main pipeline configuration file.  Key sections:

```yaml
aoi:
  # Bounding box of the Palmeral de Elche in EPSG:4326
  min_lon: -0.735
  max_lon: -0.685
  min_lat: 38.255
  max_lat: 38.290

sentinel2:
  cloud_cover_max_pct: 20
  bands: [B02, B03, B04, B08, B11, B12]

indicators:
  composite:
    weights:
      ivp: 0.40
      ieh: 0.35
      iet: 0.25
    status_thresholds:
      good: 0.70
      watch: 0.50
      concern: 0.30

  alerts:
    vegetation_decline:
      lookback_months: 3
      min_drop: 0.10
```

### Environment variables

The API reads settings from `PALMERAL_`-prefixed environment variables:

| Variable | Default | Description |
|---|---|---|
| `PALMERAL_HOST` | `0.0.0.0` | API bind address |
| `PALMERAL_PORT` | `8000` | API listen port |
| `PALMERAL_DATA_ROOT` | (project root) | Path to `data/` |
| `PALMERAL_CORS_ALLOW_ORIGINS` | `["*"]` | JSON list of CORS origins |

Use a `.env` file in development (not committed):

```bash
# .env  — do not commit this file
PALMERAL_DATA_ROOT=/srv/palmeral
PALMERAL_CORS_ALLOW_ORIGINS='["https://palmeral.example.com"]'
```

---

## Data Directories

The pipeline expects this layout under the project root:

```
data/
├── raw/                          # downloaded EO scenes (gitignored, ~GB per month)
│   ├── sentinel2/
│   └── landsat/
├── processed/                    # intermediate per-product outputs
│   ├── ndvi/
│   ├── ndwi/
│   └── lst/
└── outputs/                      # final outputs served by the API
    ├── indicators/               # IVP_YYYY-MM_huertos.{parquet,gpkg}
    ├── alerts/                   # alerts_YYYY-MM.{csv,gpkg,geojson}
    ├── geojson/                  # static vector layers
    └── observations/             # citizen observations SQLite DB
        └── observations.db
```

The boundary file **`data/raw/huertos_palmeral.gpkg`** must be obtained from
the **Ajuntament d'Elx GIS service** — it is not included in the repository.
Without it, no EO pipeline step can run.

---

## Running the Pipeline

Process one month end-to-end.  Each step reads from the previous step's
output; if a step fails, fix the error and re-run only from that step.

```bash
# 1. Ingest EO scenes
palmeral-ingest-s2      --period 2024-06   # Sentinel-2 L2A
palmeral-ingest-lst     --period 2024-06   # Landsat 8/9 LST
palmeral-ingest-climate --period 2024-06   # ERA5-Land (requires CDS)

# 2. Sub-indicators (per-huerto zonal statistics)
palmeral-ndvi --period 2024-06
palmeral-ndwi --period 2024-06
palmeral-lst  --period 2024-06

# 3. Composite indicators
palmeral-vitality       --period 2024-06   # IVP (vitality)
palmeral-water-stress   --period 2024-06   # IEH (water stress)
palmeral-thermal-stress --period 2024-06   # IET (thermal stress)
palmeral-composite      --period 2024-06   # IEP (state, combines IVP+IEH+IET)

# 4. Alerts
palmeral-alerts --period 2024-06 --summary
```

The `--summary` flag prints a compact operator-readable table to stdout.

---

## Running Tests

```bash
# Full test suite
pytest

# With coverage report
pytest --cov=palmeral --cov-report=term-missing

# Skip slow integration tests (e.g. real file I/O)
pytest -m "not slow"

# API tests only
pytest tests/api/
```

### Writing API tests

Use the `create_app` factory with a temporary data root to avoid touching
production files:

```python
from pathlib import Path
from fastapi.testclient import TestClient
from palmeral.api.app import create_app
from palmeral.api.schemas import Settings

def test_health(tmp_path: Path) -> None:
    settings = Settings(data_root=tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
```

---

## Code Style

The project uses [ruff](https://docs.astral.sh/ruff/) for linting and formatting,
and [mypy](https://mypy-lang.org/) for type checking.

```bash
# Lint (check only)
ruff check palmeral/ tests/

# Auto-fix and format
ruff check --fix palmeral/ tests/
ruff format palmeral/ tests/

# Type checking
mypy palmeral/
```

Pre-commit hooks run ruff automatically on `git commit`:

```bash
pre-commit install   # run once after cloning
```

---

## API Development

### Starting the dev server

```bash
uvicorn palmeral.api.app:app --reload --host 0.0.0.0 --port 8000
```

Interactive docs:
- **Swagger UI**: http://localhost:8000/docs
- **ReDoc**: http://localhost:8000/redoc

### Adding a new endpoint

1. Add the response schema to `palmeral/api/schemas.py`.
2. If the endpoint needs data from files, add a method to `Repository`
   in `palmeral/api/repository.py`.
3. Register the route in `palmeral/api/app.py` inside `_register_routes()`.
4. Add the OpenAPI tag to the `openapi_tags` list in `create_app()`.
5. Write a test in `tests/api/`.

### Testing observations locally

```bash
# Submit a test observation
curl -X POST http://localhost:8000/api/observations \
  -H "Content-Type: application/json" \
  -d '{"lat": 38.2699, "lon": -0.7024, "category": "damage",
       "description": "Fronds yellowing on north side."}'

# List all pending observations
curl "http://localhost:8000/api/observations?status=pending"

# Timeseries for a huerto (after pipeline has run)
curl "http://localhost:8000/api/timeseries?unit_id=HRT-0001&indicator_code=IVP"
```

---

## Adding a New Indicator

1. **Define the code** — add to `IndicatorCode` enum in `palmeral/schemas.py`.

2. **Create the module** at `palmeral/indicators/my_indicator.py`:
   - Accept `--period YYYY-MM` as a CLI argument.
   - Read from `data/processed/` or other indicator Parquets.
   - Write `MY_CODE_{period}_huertos.parquet` and `.gpkg` to
     `data/outputs/indicators/`, following the `IndicatorRecord` column schema.

3. **Register the entry point** in `pyproject.toml`:
   ```toml
   palmeral-my-indicator = "palmeral.indicators.my_indicator:main"
   ```

4. **Add thresholds** to `config/indicators.yaml`.

5. **Update the composite** (`palmeral/indicators/composite.py`) if the new
   indicator feeds into IEP — adjust weights and the `_score_row` function.

6. **Document the formula** in `docs/indicators/README.md` and add an entry
   to the formula change log at the bottom of that file.

7. **Write tests** under `tests/indicators/`.

---

## Deploying to a VPS

### Requirements

- Ubuntu 22.04 LTS (or Debian 12)
- Python 3.11
- nginx (reverse proxy + TLS)
- systemd (process supervisor)

### Install steps

```bash
git clone <repo-url> /srv/palmeral
cd /srv/palmeral
python3.11 -m venv .venv
source .venv/bin/activate
pip install -e .
```

Create `/etc/systemd/system/palmeral-api.service`:

```ini
[Unit]
Description=Observatorio del Palmeral API
After=network.target

[Service]
Type=exec
User=palmeral
Group=palmeral
WorkingDirectory=/srv/palmeral
EnvironmentFile=/srv/palmeral/.env
ExecStart=/srv/palmeral/.venv/bin/palmeral-api
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

```bash
systemctl daemon-reload
systemctl enable --now palmeral-api
```

### nginx reverse proxy

```nginx
server {
    listen 443 ssl;
    server_name palmeral.example.com;

    # SSL certificates (e.g. from Let's Encrypt)
    ssl_certificate     /etc/letsencrypt/live/palmeral.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/palmeral.example.com/privkey.pem;

    location /api/ {
        proxy_pass         http://127.0.0.1:8000;
        proxy_set_header   Host $host;
        proxy_set_header   X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header   X-Forwarded-Proto $scheme;
    }

    location ~ ^/(health|docs|redoc|openapi.json) {
        proxy_pass http://127.0.0.1:8000;
    }
}
```

Update `PALMERAL_CORS_ALLOW_ORIGINS` in `.env` to restrict to the frontend domain.

---

## Monthly Cron Job

Add to the `palmeral` user's crontab (`crontab -e`):

```cron
# Run on the 5th of each month.
# Sentinel-2 scenes have a 2–4 day processing delay, so the 5th is safe for
# the preceding calendar month's composite.
0 2 5 * * /srv/palmeral/.venv/bin/palmeral-process >> /var/log/palmeral/process.log 2>&1
```

`palmeral-process` (entry point in `palmeral/process/cli.py`, not yet
implemented) will orchestrate all pipeline steps for the preceding calendar
month.  Until it exists, run the individual steps listed in the
"Running the Pipeline" section above via a shell script.

Rotate logs to avoid unbounded growth:

```bash
# /etc/logrotate.d/palmeral
/var/log/palmeral/process.log {
    monthly
    rotate 12
    compress
    missingok
    notifempty
}
```

---

## Citizen Observations — Admin Review

Citizens submit observations via the map UI (`POST /api/observations`).
All submissions start with `status = "pending"` and are invisible on the
public map until a moderator promotes them to `validated` or `linked`.

### Status lifecycle

```
pending ──→ validated ──→ linked
   │             │           │
   │             └──→ rejected
   │                      │
   └──────────────────────┘  (re-open)
```

| Status      | Meaning |
|-------------|---------|
| `pending`   | Freshly submitted; not yet reviewed. |
| `validated` | Moderator confirmed it is genuine; shown on public map. |
| `rejected`  | Spam, duplicate, or out-of-area; hidden from map. |
| `linked`    | Validated **and** spatially linked to a specific huerto (sets `huerto_id`). |

### Setting up the admin token

```bash
# Generate a secure token (do this once on the server):
python -c "import secrets; print(secrets.token_hex(32))"

# Add it to your .env or systemd environment:
PALMERAL_ADMIN_TOKEN=<generated-token>
```

> **TODO**: The `X-Admin-Token` shared-secret mechanism is a temporary stub.
> Replace it with JWT / OAuth2 (`FastAPI.OAuth2PasswordBearer`) before
> operating with multiple moderators or public-facing deployments.
> See `palmeral/api/app.py` — the `update_observation` handler — for the
> full TODO comment and planned migration path.

### Admin operations (curl examples)

**Validate** a pending observation:
```bash
curl -X PATCH https://palmeral.example.com/api/observations/<obs-id> \
  -H "X-Admin-Token: $PALMERAL_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"status": "validated"}'
```

**Reject** a spam submission:
```bash
curl -X PATCH https://palmeral.example.com/api/observations/<obs-id> \
  -H "X-Admin-Token: $PALMERAL_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"status": "rejected", "rejection_reason": "Duplicate report — same location as obs-abc."}'
```

**Link** to a huerto after validation:
```bash
curl -X PATCH https://palmeral.example.com/api/observations/<obs-id> \
  -H "X-Admin-Token: $PALMERAL_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"status": "linked", "huerto_id": "HRT-0042"}'
```

**Re-open** a rejected observation:
```bash
curl -X PATCH https://palmeral.example.com/api/observations/<obs-id> \
  -H "X-Admin-Token: $PALMERAL_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"status": "pending"}'
```

### Review workflow (manual)

1. **List pending observations** — call `GET /api/observations?status=pending` or
   open the API docs at `/docs`.
2. **Inspect** — open `GET /api/observations/<obs-id>` to read description and photo_ref.
3. **Decide**:
   - Genuine and useful → PATCH `status: validated`
   - Matches a known huerto → PATCH `status: linked` + `huerto_id`
   - Spam / out of area → PATCH `status: rejected` + `rejection_reason`
4. **Verified observations** appear automatically on the map via
   `GET /api/observations/map-layer`.

### Spatial join (linking to a huerto)

Currently `huerto_id` is set manually by the moderator.  Future automation:

1. On `PATCH status=validated`, run a PostGIS `ST_Within` query against the
   huerto polygon layer to find the enclosing huerto.
2. If found, auto-set `huerto_id` and promote to `linked` in one step.
3. This requires migrating from SQLite to PostgreSQL/PostGIS (see
   `palmeral/api/observations.py` — Migration section).

---

## Testing

### Running the suite

```bash
# Full suite (requires dev extras: pip install -e ".[dev]")
make test
# or
python -m pytest

# Unit tests only (fastest — no API or integration tests)
make test-fast
# or
python -m pytest tests/unit/ -x

# With coverage report
make test-cov
# or
python -m pytest --cov=palmeral --cov-report=term-missing
```

The suite runs in well under 10 seconds on a laptop.  No network access or live
EO credentials are needed; the STAC / ERA5 layers are not exercised.

### Suite structure

```
tests/
├── conftest.py              ← shared fixtures (rasters, GDFs, API client)
├── fixtures/
│   └── huertos_3.geojson   ← 3-polygon vector fixture (committed, EPSG:4326)
├── unit/
│   ├── test_formula.py     ← clip_01, normalize_linear, normalize_anomaly,
│   │                          validate_weights, redistribute_weights,
│   │                          weighted_score, compute_uncertainty
│   ├── test_composite.py   ← IEP _score_row, _classify_status, formula consistency
│   └── test_zonal.py       ← zonal_stats_from_cog (tiny in-memory GeoTIFF)
├── api/
│   ├── test_health.py      ← GET /health
│   └── test_observations.py← full CRUD lifecycle + map-layer + admin PATCH
└── test_validation.py      ← palmeral.utils.validation module
```

### Fixtures

All spatial and tabular fixtures are generated programmatically in `conftest.py`
from known synthetic values.  No binary raster files are committed to the
repository.

| Fixture | Scope | Description |
|---|---|---|
| `huertos_gdf` | session | Three 33 m polygons in EPSG:25830 |
| `tiny_cog` | function | 8×8 float32 GeoTIFF, col-index values, rows 4–7 = nodata |
| `all_nodata_cog` | function | 4×4 GeoTIFF, all pixels = -9999 |
| `indicator_parquet` | function | IVP/IEH/IET/IEP parquet files for 3 units × 2 periods |
| `api_client` | function | FastAPI TestClient with tmp data root + test admin token |
| `fixtures_dir` | session | Path to `tests/fixtures/` for committed GeoJSON files |

### Validation module

`palmeral/utils/validation.py` provides reusable checks for the pipeline:

```python
from palmeral.utils.validation import (
    assert_crs,              # raises if CRS ≠ expected (default EPSG:25830)
    check_geometry_validity, # returns list of invalid feature IDs
    validate_indicator_schema,  # column + range checks; pandera if available
    missing_data_report,    # which (code, period) files / units are absent
)

# Example: guard at pipeline entry point
assert_crs(huertos_gdf)                      # must be EPSG:25830
assert_crs(output_gdf, expected="EPSG:4326") # delivery layer

errors = validate_indicator_schema(df, "IEP", strict=True)
if errors:
    raise ValueError("\n".join(errors))

report = missing_data_report(
    indicators_dir,
    expected_periods=["2024-01", "2024-02"],
    expected_units=huerto_ids,
)
if report["missing_files"]:
    logger.warning("Missing indicator files: %s", report["missing_files"])
```

### Writing new tests

- **Unit tests** for pure functions go in `tests/unit/`.  Use `pytest.approx`
  for floating-point comparisons; calculate expected values by hand from the
  formula documentation.
- **API tests** go in `tests/api/`.  Use the `api_client` fixture; avoid
  touching `palmeral.api.app.app` (the module-level singleton) directly.
- **Do not mock the database** — the observation store uses an in-memory SQLite
  file created per test via `tmp_path`.  Mocking the ORM layer would hide the
  real schema and constraint behaviour.
- **Do not call live EO APIs** — use synthetic parquet / raster fixtures instead.
  Mark any test that genuinely requires network access with `@pytest.mark.network`
  and exclude it from CI with `-m "not network"`.
