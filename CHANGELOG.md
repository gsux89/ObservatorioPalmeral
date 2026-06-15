# Changelog

All notable changes to this project will be documented here.

Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Versioning: [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

> Pre-1.0 versions (0.x.y) make no stability guarantees. Breaking changes
> may occur between any two releases.

---

## [Unreleased]

### Added
- Nothing yet.

---

## [0.0.1] — 2026-06-12

### Added
- Repository scaffold: `palmeral/` Python package with six submodule stubs
  (`ingest`, `process`, `indicators`, `api`, `bulletin`, `utils`).
- `data/` folder hierarchy (`raw/`, `interim/`, `processed/`, `outputs/`)
  with `.gitkeep` files and one-line README descriptions.
- `config/config.yaml`: central configuration for AOI, CRS, data paths,
  date range, STAC/GEE toggles, indicator thresholds, and API settings.
- `pyproject.toml`: package metadata, pinned dependencies, optional
  `[gee]` and `[dev]` extras, ruff/mypy/pytest configuration.
- `.gitignore` tuned for Python + geospatial + large data files.
- Product documentation: `docs/product/` (mvp, users, modules).
- Architecture documentation: `docs/architecture/` (system architecture,
  data architecture, three ADRs).
- Documentation index (`docs/README.md`) and stubs for methodology,
  data-sources, indicators, limitations, user guide, developer guide.
- `CONTRIBUTING.md`, `CHANGELOG.md`, `LICENSE` (EUPL-1.2).

[Unreleased]: https://github.com/YOUR_ORG/observatorio-palmeral-elche/compare/v0.0.1...HEAD
[0.0.1]: https://github.com/YOUR_ORG/observatorio-palmeral-elche/releases/tag/v0.0.1
