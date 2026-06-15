# Changelog

All notable changes to this project will be documented here.

Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Versioning: [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

> Pre-1.0 versions (0.x.y) make no stability guarantees.  Breaking changes
> may occur between any two releases.

---

## [Unreleased]

### Added
- Nothing yet.

---

## [0.1.0] — 2026-06-15

First functional MVP.  The full pipeline from satellite ingest to the
public-facing dashboard is implemented and tested end-to-end.

### What the MVP delivers

**EO data pipeline (`palmeral/ingest/`, `palmeral/indicators/`)**
- Sentinel-2 L2A ingest via STAC (Element84 Earth Search or Microsoft
  Planetary Computer): AOI-windowed COG reads, SCL cloud masking, monthly
  median compositing in EPSG:25830.
- Landsat 8/9 Collection 2 Level-2 ingest: LST (ST_B10) with QA_PIXEL
  masking and K→°C conversion.
- ERA5-Land ingest via CDS API: monthly precipitation (`tp`) and soil
  moisture (`swvl1`) with 1991–2020 anomaly baseline.
- CHIRPS v2.0 ingest via HTTP COG: no-auth alternative precipitation source.
- Spectral index computation: NDVI, NDMI, NDRE, NDWI.
- Per-huerto zonal statistics via `rasterstats` (mean, median, std, count).

**Composite indicators**
- **IVP** — Índice de Vitalidad del Palmeral (vitality):
  NDVI level (w=0.40) + NDVI 36-month anomaly (w=0.35) + NDMI (w=0.25).
- **IEH** — Índice de Estrés Hídrico (water stress):
  NDMI (w=0.30) + NDRE (w=0.20) + precip anomaly (w=0.30) + SM anomaly (w=0.20).
- **IET** — Índice de Estrés Térmico (thermal stress):
  LST spatial anomaly (w=0.40) + LST temporal anomaly (w=0.60).
- **IEP** — Índice de Estado del Palmeral (top-level composite):
  0.40·IVP + 0.35·(1−IEH) + 0.25·(1−IET), four status classes
  (good/watch/concern/critical).
- Uncertainty model: missing-input penalty (×0.80) + pixel-coverage penalty
  (×0.20); IEP takes max of component uncertainties.
- Weight redistribution when any component input is unavailable.

**Alert system (`palmeral/indicators/alerts.py`)**
- Four alert types: VEGETATION_DECLINE (3-month IVP trend), THERMAL_STRESS
  (IET ≥ 0.65), MOISTURE_STRESS (IEH ≥ 0.60), COMPOSITE_CRITICAL (IEP ≤ 0.35).
- Priority ranking: `priority_score = severity × confidence`.
- Uncertainty guard: alerts with uncertainty ≥ 0.40 flagged `needs_verification`.

**FastAPI backend (`palmeral/api/`)**
- Read-only REST API: health, layers, indicators, time-series, alerts,
  citizen observations (GET + POST).
- Admin moderation endpoint: `PATCH /api/observations/{id}` (X-Admin-Token).
- SQLite observation store via SQLModel; in-memory or file-backed.
- CSV download: `GET /api/downloads/alerts/{period}/priority_zones`.
- Swagger UI (`/docs`) and ReDoc (`/redoc`).

**React dashboard (`frontend/`)**
- MapLibre GL map with per-huerto choropleth for IVP, IEH, IET, IEP.
- Time slider: step through all processed months.
- Huerto detail panel: component scores, time-series chart, confidence badge.
- Alert panel: ranked list with severity bars and verification flags.
- Layer selector: switch between indicators and citizen observations layer.
- Downloads section: GeoJSON and CSV export buttons.
- Citizen observation form with map-click location picker.
- Legend, methodology page, responsive layout.

**Deployment and CI**
- Multi-stage `Dockerfile` for backend (GDAL geospatial deps).
- `frontend/Dockerfile` (Vite → nginx) with SPA fallback and API proxy.
- `docker-compose.yml`: backend + frontend + persistent data volume.
- GitHub Actions workflow (`.github/workflows/pages.yml`): export static
  JSON → build with `VITE_STATIC_MODE=true` → deploy to GitHub Pages.
- `scripts/export_static.py`: converts all pipeline outputs to static JSON
  matching live API response shapes exactly.
- `Makefile`: `up`, `down`, `logs`, `build`, `restart`, `test`, `lint`,
  `validate-cfg`, `clean`.

**Monthly bulletin (`palmeral/bulletin/`)**
- Markdown bulletin with maps, time-series charts, priority-zones table,
  climate context, and plain-language executive summary.
- Jinja2 template; convertible to PDF via Pandoc.

**Tests**
- 181 tests across unit, API, and validation suites.
- No network access or live credentials required.
- Key fixtures: synthetic rasters, 3-polygon huerto GeoDataFrame,
  in-memory SQLite observation store.

**Documentation (complete)**
- `docs/user-guide.md`: non-technical guide for citizens and technicians.
- `docs/developer-guide.md`: full developer reference including setup,
  pipeline, bulletin, static export, reproducibility, common problems.
- `docs/deployment.md`: three deployment paths with environment-variable
  reference and decision flowchart.
- `docs/methodology/README.md`: end-to-end methodology with exact formulas,
  band definitions, compositing, baseline computation, and alert logic.
- `docs/data-sources/README.md`: every dataset with resolution, revisit,
  access, licence, and caveats.
- `docs/indicators/README.md`: IVP, IEH, IET, IEP reference with exact
  weights and thresholds sourced from `config/indicators.yaml`.
- `docs/limitations.md`: thorough and honest — resolution limits, cloud
  gaps, coarse climate layers, unvalidated thresholds, explicit "do not
  use for X" statements.

### Known issues

- Huerto polygon layer (`data/raw/ancillary/huertos_palmeral.gpkg`) not
  yet obtained from the Ajuntament d'Elx.  Pipeline cannot run against the
  real Palmeral without it.
- Citizen observation moderation uses a shared-secret (`X-Admin-Token`)
  stub; not suitable for multiple moderators without JWT/OAuth2 upgrade.
- NDWI (McFeeters) is computed as a standalone layer but is not an input
  to any composite indicator; the `data/catalogue.yaml` entry for
  `processed-ieh-huerto` incorrectly describes it as using NDWI rather
  than NDMI + NDRE.  No impact on indicator values.

---

## [0.0.1] — 2026-06-12

### Added
- Repository scaffold: `palmeral/` Python package with six submodule stubs
  (`ingest`, `process`, `indicators`, `api`, `bulletin`, `utils`).
- `data/` folder hierarchy with `.gitkeep` files and README descriptions.
- `config/config.yaml`: central configuration for AOI, CRS, data paths,
  date range, STAC/GEE toggles, and API settings.
- `pyproject.toml`: package metadata, pinned dependencies, optional
  `[gee]`, `[era5]`, and `[dev]` extras, ruff/mypy/pytest configuration.
- `.gitignore` tuned for Python + geospatial + large data files.
- Product documentation: `docs/product/` (mvp, users, modules).
- Architecture documentation: `docs/architecture/` (system architecture,
  data architecture, three ADRs).
- Documentation index (`docs/README.md`) and stubs for all guides.
- `CONTRIBUTING.md`, `CHANGELOG.md`, `LICENSE` (EUPL-1.2).

---

[Unreleased]: https://github.com/gsux89/ObservatorioPalmeral/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/gsux89/ObservatorioPalmeral/releases/tag/v0.1.0
[0.0.1]: https://github.com/gsux89/ObservatorioPalmeral/releases/tag/v0.0.1
