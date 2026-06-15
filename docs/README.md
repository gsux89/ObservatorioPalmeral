# Documentation — Observatorio del Palmeral de Elche

Start here.  This index links to every document in the project.

---

## For users and managers

| Document | Who it is for |
|----------|--------------|
| [user-guide.md](user-guide.md) | Citizens, educators, grove technicians — how to read the map, interpret alerts, submit observations, download data |
| [limitations.md](limitations.md) | Everyone who acts on indicator values — what the platform cannot reliably detect, and explicit "do not use for X" guidance |

---

## For developers and operators

| Document | Purpose |
|----------|---------|
| [developer-guide.md](developer-guide.md) | Full setup, pipeline execution, API dev, testing, bulletin generation, deployment, common problems |
| [deployment.md](deployment.md) | Three deployment paths (GitHub Pages, Fly.io/Render/VPS, local Docker) with cost estimates and environment-variable reference |

---

## Methodology and data

| Document | Purpose |
|----------|---------|
| [methodology/README.md](methodology/README.md) | End-to-end EO processing chain: data acquisition, cloud masking, compositing, zonal aggregation, indicator formulas with exact values, alert logic |
| [data-sources/README.md](data-sources/README.md) | Every input dataset — resolution, revisit, access method, licence, caveats; linked to `data/catalogue.yaml` |
| [data-sources/naming-conventions.md](data-sources/naming-conventions.md) | File naming specification for all pipeline outputs |
| [indicators/README.md](indicators/README.md) | IVP, IEH, IET, IEP — definition, formula, weights, normalisation, interpretation, uncertainty handling |

---

## Product and architecture

| Document | Purpose |
|----------|---------|
| [product/mvp.md](product/mvp.md) | MVP scope: what ships in v0.1, what is deferred, the single key deliverable |
| [product/users.md](product/users.md) | Four user types with goals, needs, and example tasks |
| [product/modules.md](product/modules.md) | Seven monitoring modules with now/later splits |
| [architecture/system-architecture.md](architecture/system-architecture.md) | Layer diagram, component responsibilities, hosting model |
| [architecture/data-architecture.md](architecture/data-architecture.md) | Folder layout, storage formats, CRS policy, git/gitignore policy |
| [architecture/decisions.md](architecture/decisions.md) | ADR log: STAC access, precompute-then-serve, GeoPackage + COG |

---

## Project root documents

| Document | Purpose |
|----------|---------|
| [../README.md](../README.md) | Project summary, quickstart, repository layout |
| [../CONTRIBUTING.md](../CONTRIBUTING.md) | How to report issues and contribute code |
| [../CHANGELOG.md](../CHANGELOG.md) | Version history |
| [../LICENSE](../LICENSE) | EUPL-1.2 |
