# Architecture Decision Records — Observatorio del Palmeral de Elche

> Lightweight ADR log. Each record captures what was decided, why, and what was rejected.
> Add a new entry whenever a non-obvious technical choice is made. Superseded decisions are marked, not deleted.

---

## ADR-001 — Hybrid EO access: STAC/cloud-native + optional Google Earth Engine

**Status:** Accepted  
**Date:** 2026-06

### Decision

The primary EO data access method is **STAC catalogue queries** against public catalogues (Element84 Earth Search for Sentinel-2, Microsoft Planetary Computer for Landsat), using `pystac-client` and `odc-stac` to stream or download Cloud-Optimised GeoTiffs. Google Earth Engine (GEE) is supported as an **optional accelerator** — primarily for composite generation and LST retrieval — but is not a hard dependency.

### Reasoning

| Factor | STAC/cloud-native | Google Earth Engine |
|---|---|---|
| Open-source toolchain | Yes | No (proprietary API) |
| Local-first operation | Yes (download scenes) | No (server-side only) |
| Processing control | Full | Limited to GEE primitives |
| Ease of getting started | Moderate | Low (project approval needed) |
| Scale for small AOI | Sufficient | Overkill |
| Risk of access loss | Low (public catalogues) | Medium (policy/quota changes) |

GEE is useful for rapid prototyping and for LST products where the Landsat Collection 2 ST pipeline is already implemented. But building a hard dependency on a proprietary API for a civic monitoring tool is undesirable long-term.

### Rejected alternatives

- **GEE-only:** Too much lock-in; access depends on Google approval and continued free tier.
- **Download-only (no streaming):** Storage costs become significant at scale; COG streaming is better.
- **Sentinel Hub:** Commercial after trial; not justified for v1 budget.

### Consequences

- Processing scripts must abstract the data-access step behind a simple interface so either source can be swapped.
- GEE scripts live in a separate `processing/gee/` subfolder and are clearly marked as optional.
- Documentation must explain how to run without GEE so the project is fully reproducible for any contributor.

---

## ADR-002 — Precompute-then-serve rather than compute-on-request

**Status:** Accepted  
**Date:** 2026-06

### Decision

All spatial analysis and indicator computation happens in a **batch processing step** that runs offline (monthly). The API and frontend serve only **precomputed artifacts** stored as flat files. The API performs no spatial queries, no raster computation, and no database joins at request time.

### Reasoning

On-demand computation is attractive but introduces complexity that a solo developer cannot sustain:

- **Reliability:** a long-running EO computation in a web request context is fragile (timeouts, memory spikes).
- **Cost:** server resources required for on-demand compute are significantly higher.
- **Latency:** zonal statistics over 200 huertos on a raster scene take seconds to minutes — unacceptable for a web request.
- **Simplicity:** flat-file serving is trivially cacheable, debuggable, and deployable. The entire API could be replaced by a CDN for static files.

The trade-off is staleness: the dashboard always shows last month's data, never live. This is acceptable for the monitoring cadence of the Palmeral (Sentinel-2 revisit is 5 days, but monthly composites are the meaningful unit for vegetation health).

### Rejected alternatives

- **On-demand compute via FastAPI + rasterio:** Too slow and resource-intensive for a small server.
- **Serverless functions with EO computation:** Timeouts are prohibitive; cold starts add latency.
- **Tile server + real-time query:** Correct for a GIS platform, overengineered for this use case.

### Consequences

- The API is extremely simple (read files, return JSON). This is intentional.
- A monthly batch job must be reliable enough that stale data is caught and surfaced to users (via `meta/coverage.json`).
- Future on-demand features (e.g. custom date ranges) require rethinking this decision — acceptable as a v2 problem.

---

## ADR-003 — GeoPackage + COG as canonical storage formats

**Status:** Accepted  
**Date:** 2026-06

### Decision

- **GeoPackage (.gpkg)** is the canonical format for all vector and geometry-attached indicator data in the `data/processed/` layer.
- **Cloud-Optimised GeoTIFF (COG)** is the canonical format for all raster data in `data/raw/`.
- Parquet is used for flat tabular time-series (no geometry) in `data/processed/timeseries/`.
- GeoJSON is used only in `data/outputs/` as a web-delivery format — it is generated, not stored as source of truth.

### Reasoning

**GeoPackage over Shapefile:**
- Single file (no `.shx`, `.dbf`, `.prj` companion files).
- No 255-character column name limit; no 2 GB size limit.
- Supports multiple layers in one file.
- OGC standard; GDAL/QGIS/GeoPandas native support.
- No licence encumbrance.

**GeoPackage over PostGIS:**
- No server required; file is portable.
- Sufficient for the data volumes involved (~200 huertos × 12 months × N indicators).
- Can be opened directly in QGIS by any collaborator with no setup.

**COG over standard GeoTIFF:**
- Supports HTTP range requests — scenes can be read partially without full download.
- Compatible with STAC-sourced data (all major catalogues distribute COGs).
- Efficient for cloud-hosted archives.

**Parquet over CSV:**
- Typed columns (no silent type coercion on read).
- Fast columnar reads for time-series slicing.
- Compact storage.

**GeoJSON for outputs only:**
- Web-native and MapLibre-compatible, but verbose and slow for analysis.
- Treating it as a generated artifact (not a source) means it can always be regenerated from GeoPackage.

### Rejected alternatives

- **Shapefile:** Legacy format; file-set management is error-prone; column name limits cause real problems.
- **FlatGeobuf:** Good format, but less tooling support for non-technical collaborators (QGIS only added support recently).
- **PostGIS from the start:** Correct at scale; unjustified operational overhead for v1.
- **CSV for geometry-attached data:** No spatial indexing; prone to CRS ambiguity.

### Consequences

- All processing scripts must output `.gpkg` for spatial data. Any script that writes a Shapefile is considered a bug.
- `data/outputs/` GeoJSON files are always regenerated from `.gpkg` sources — never edited directly.
- QGIS can open any file in `data/processed/` directly, which makes ad-hoc inspection straightforward for collaborators.

---

## Adding new records

Copy this template for each new decision:

```markdown
## ADR-00N — Title

**Status:** Accepted | Superseded by ADR-00X | Proposed  
**Date:** YYYY-MM

### Decision
[What was decided, in one paragraph.]

### Reasoning
[Why. Tables and bullet points are fine.]

### Rejected alternatives
[What else was considered and why it was not chosen.]

### Consequences
[What this decision implies for future work.]
```
