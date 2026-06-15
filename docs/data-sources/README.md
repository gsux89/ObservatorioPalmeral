# Data Sources

Every dataset consumed or produced by the Observatorio del Palmeral pipeline.
Machine-readable metadata for all entries lives in `data/catalogue.yaml`
(validated by `palmeral/utils/catalogue.py`).

---

## Quick reference

| Dataset | Resolution | Revisit | Access | Licence | Status |
|---------|-----------|---------|--------|---------|--------|
| Sentinel-2 L2A | 10/20 m | ~5 days | STAC (public) | Copernicus open | ✅ v1 |
| Landsat 8/9 C2 L2 | 30 m (LST ~100 m) | ~8 days combined | STAC (public) | USGS public domain | ✅ v1 |
| ERA5-Land precipitation | ~9 km | Monthly | CDS API (free account) | Copernicus licence | ✅ v1 |
| ERA5-Land soil moisture | ~9 km | Monthly | CDS API (free account) | Copernicus licence | ✅ v1 |
| ERA5 2 m temperature | ~31 km | Monthly | CDS API (free account) | Copernicus licence | ✅ v1 (context only) |
| CHIRPS v2.0 precipitation | ~5 km | Monthly | HTTP (no auth) | CC0 1.0 | ✅ v1 (alternative) |
| Huerto polygons | ~1–100 m | Static | Ajuntament d'Elx (pending) | TBD | ⚠️ **Not yet obtained** |
| Elche municipal boundary | Cadastral | Static | IGN (CC-BY 4.0) | CC-BY 4.0 | ✅ v1 |
| UNESCO core/buffer zone | — | Static | UNESCO/Ajuntament (pending) | TBD | ⚠️ Not yet obtained |
| SMAP soil moisture | ~36 km | ~3 days | NASA EarthData | Open | 🔜 Later |
| Sentinel-1 backscatter | 10 m | ~6 days | STAC (public) | Copernicus open | 🔜 Later |

---

## EO sources

### Sentinel-2 Level-2A Surface Reflectance

| Attribute | Value |
|-----------|-------|
| Provider | ESA Copernicus / Element84 Earth Search |
| STAC endpoint | `https://earth-search.aws.element84.com/v1` |
| Collection ID | `sentinel-2-l2a` |
| Spatial resolution | 10 m (B03, B04, B08); 20 m (B05, B11, SCL) |
| Temporal coverage | 2017-03 onwards (Sentinel-2A); 2017-03 combined (A+B) |
| Revisit frequency | ~5 days (A+B combined) |
| Access method | COG HTTP range requests via STAC — no account required |
| Licence | Copernicus Data Licence (free, worldwide, open) |
| Licence URL | sentinel.esa.int/documents/247904/690755/Sentinel_Data_Legal_Notice |
| Catalogue entry | `sentinel2-l2a` in `data/catalogue.yaml` |

**Bands used:**

| Band | Wavelength | Resolution | Purpose |
|------|-----------|-----------|---------|
| B03 | 560 nm Green | 10 m | NDWI (McFeeters, standalone) |
| B04 | 665 nm Red | 10 m | NDVI |
| B05 | 705 nm Red Edge 1 | 20 m | NDRE |
| B08 | 842 nm NIR broad | 10 m | NDVI, NDMI, NDRE |
| B11 | 1610 nm SWIR-1 | 20 m | NDMI |
| SCL | Scene classification | 20 m | Cloud / cloud-shadow masking |

**Known caveats:**
- SCL-based cloud masking is imperfect; cloud-shadow misclassification increases in winter and in orographic terrain. The Palmeral is flat so shadowing artefacts are minimal, but residual haze can depress NDVI ≈ 0.02–0.05.
- NDVI saturates above ≈ 0.85 in dense, closed-canopy vegetation. For the healthiest palms, IVP effectively plateaus; differences between high-vigour huertos are unreliable.
- 20 m bands (B05, B11) are resampled to 10 m for processing uniformity; this introduces mild smoothing at huerto boundaries.
- The pipeline processes only the AOI window, not full scenes, so no orbit-level radiometric consistency check is performed. In rare cases a scene-level miscalibration (e.g., detector anomaly) could affect one month's composite.

---

### Landsat 8/9 Collection 2 Level-2 Surface Temperature

| Attribute | Value |
|-----------|-------|
| Provider | USGS / Microsoft Planetary Computer |
| STAC endpoint | `https://planetarycomputer.microsoft.com/api/stac/v1` |
| Collection ID | `landsat-c2-l2` |
| Spatial resolution | 30 m (distributed); native TIRS thermal ≈ 100 m |
| Temporal coverage | Landsat 8: 2013-04 onwards; Landsat 9: 2021-10 onwards |
| Revisit frequency | 16 days per satellite; ≈ 8 days combined (8+9) |
| Path/row | 199/033 and 199/034 |
| Access method | COG HTTP range requests via STAC |
| Licence | USGS public domain (no restrictions on use or redistribution) |
| Licence URL | usgs.gov/faqs/are-there-any-restrictions-use-or-redistribution-landsat-data |
| Catalogue entry | `landsat-c2-l2` in `data/catalogue.yaml` |

**Band used:**

| Band | Name | Resolution | Purpose |
|------|------|-----------|---------|
| ST_B10 | Surface Temperature | 30 m (native 100 m) | Land Surface Temperature (IET) |
| QA_PIXEL | Quality Assessment | 30 m | Cloud / shadow masking |

**LST conversion:**
```
LST [K]  = DN × 0.00341802 + 149.0
LST [°C] = LST [K] − 273.15
```

**Known caveats:**
- The thermal infrared sensor (TIRS) has a native ground resolution of ≈ 100 m. USGS distributes the LST product resampled to 30 m for geometric consistency, but the effective spatial detail is still ≈ 100 m. Small huertos (< 100 × 100 m) receive LST values that are averaged over an area larger than the huerto itself, mixing in neighbouring land cover (roads, buildings, bare soil).
- `all_touched=True` rasterisation is used to ensure very small huertos get at least one pixel. The `min_valid_pixels: lst: 1` threshold (from `config/indicators.yaml`) reflects this — one pixel is acceptable for LST, but uncertainty is elevated.
- When only one path/row covers the AOI in a month, the 16-day revisit may not yield more than 2–3 cloud-free scenes; the monthly median is computed from whatever is available.
- Landsat 8 TIRS had a stray-light correction issue prior to Collection 2 processing; Collection 2 L2 ST_B10 includes the correction. Pre-Collection 2 data is not used.

---

## Climate and reanalysis

### ERA5-Land Monthly Precipitation (~9 km)

| Attribute | Value |
|-----------|-------|
| Provider | ECMWF / Copernicus Climate Data Store (CDS) |
| Variable | `total_precipitation` (tp) |
| Dataset | `reanalysis-era5-land-monthly-means` |
| Spatial resolution | 0.1° × 0.1° (≈ 9 km) |
| Temporal coverage | 1950-01 to present (≈ 2 months lag) |
| Access method | `cdsapi` Python library; requires `~/.cdsapirc` with CDS API key |
| Licence | Copernicus Licence to Use Copernicus Products |
| Licence URL | cds.climate.copernicus.eu/api/v2/terms/static/licence-to-use-copernicus-products.pdf |
| Catalogue entry | `era5land-monthly-precip` in `data/catalogue.yaml` |

**Unit conversion:** the CDS `monthly_averaged_reanalysis` product returns `tp`
as a **mean daily rate in m/day**, not accumulated monthly total.
The pipeline multiplies by `days_in_month × 1000` to obtain mm/month
(controlled by `climate.era5land.precip_is_daily_rate: true` in
`config/config.yaml`).  If this flag is ever set to `false`, the raw
NetCDF value should be in m/month — verify before changing.

**Spatial caveat:** at ~9 km resolution, the entire Palmeral AOI
(~5 × 3 km) falls within approximately 1 ERA5-Land grid cell.
ERA5-Land precipitation is an AOI-wide context value; it shifts all
huertos' IEH scores uniformly.  No spatial differentiation within the
Palmeral is possible from this source.

---

### ERA5-Land Monthly Soil Moisture, Layer 1 (0–7 cm, ~9 km)

| Attribute | Value |
|-----------|-------|
| Provider | ECMWF / Copernicus Climate Data Store |
| Variable | `volumetric_soil_water_layer_1` (swvl1) |
| Dataset | `reanalysis-era5-land-monthly-means` |
| Spatial resolution | 0.1° × 0.1° (≈ 9 km) |
| Units | m³/m³ (volumetric water content) |
| Typical range for Elche | 0.02 (very dry) – 0.20 (wet event) |
| Catalogue entry | `era5land-monthly-sm` in `data/catalogue.yaml` |

swvl1 represents the top 7 cm of soil.  For date palms with deep root
systems, upper-layer soil moisture is a lagging indicator of actual root-zone
water availability.  However, it responds rapidly to precipitation events
and is the best freely available gridded proxy at monthly timescales.

---

### ERA5 Monthly Mean 2 m Air Temperature (~31 km)

| Attribute | Value |
|-----------|-------|
| Variable | `2m_temperature` (t2m) |
| Dataset | `reanalysis-era5-single-levels-monthly-means` |
| Resolution | ~0.25° × 0.25° (≈ 31 km) |
| Units | Kelvin (subtract 273.15 for °C) |
| Role in pipeline | Contextual metadata in the bulletin only |
| Catalogue entry | `era5-monthly-t2m` in `data/catalogue.yaml` |

Not an input to any composite indicator.  Shown alongside LST in the bulletin
to help distinguish regional warming trends from local urban heat island effects.

---

### CHIRPS v2.0 Monthly Precipitation (~5 km)

| Attribute | Value |
|-----------|-------|
| Provider | UCSB Climate Hazards Group (CHG) |
| Resolution | 0.05° × 0.05° (≈ 5 km) |
| Temporal coverage | 1981-01 to present (~3-week lag) |
| Spatial coverage | 50°S – 50°N (Elche at 38°N is within range) |
| Access method | COG HTTP range requests from UCSB CDN — **no authentication** |
| Units | mm/month (native) |
| Licence | CC0 1.0 Public Domain Dedication |
| Licence URL | creativecommons.org/publicdomain/zero/1.0/ |
| Catalogue entry | `chirps-monthly-precip` in `data/catalogue.yaml` |

CHIRPS is a satellite-gauge merged product; its precipitation estimates
include gauge data where available and are generally more accurate than
ERA5-Land in orographically complex terrain.  For the flat Palmeral AOI, the
difference from ERA5-Land is small.  CHIRPS is the recommended alternative
when CDS API access is unavailable.

---

## Ancillary / boundary data

### Huerto Polygons — **CRITICAL: NOT YET OBTAINED**

| Attribute | Value |
|-----------|-------|
| Description | Individual orchard polygon layer for the Palmeral de Elche |
| Expected format | GeoPackage, EPSG:25830 |
| Expected path | `data/raw/ancillary/huertos_palmeral.gpkg` |
| Required column | `huerto_id` (stable, unique identifier per orchard) |
| Source (intended) | Ajuntament d'Elx, Plan Especial de Protección del Palmeral (PEPPA) |
| Contact | urbanisme@elx.es or UNESCO site manager |
| Licence | TBD — verify with Ajuntament d'Elx before redistribution |
| Catalogue entry | `huertos-palmeral` in `data/catalogue.yaml` |

**This layer is the primary spatial unit for all indicators.  No indicator
can be computed without it.**

Without the authoritative huerto boundaries, the pipeline falls back to a
test fixture (`tests/fixtures/huertos_3.geojson`) for development purposes
only.  The fallback uses 3 synthetic huertos that do not represent the real
Palmeral and must not be used for production outputs.

**Fallback:** SIGPAC (sigpac.mapa.gob.es) provides agricultural parcel
boundaries for Spain and can be used as a partial substitute, but it does
not preserve individual huerto subdivisions and may merge or split orchard
units differently from the PEPPA layer.

---

### Elche Municipal Boundary

| Attribute | Value |
|-----------|-------|
| Source | IGN Centro de Descargas |
| Download | centrodedescargas.cnig.es → "Líneas límite municipales" |
| Filter | INE code 03065 |
| Format | GeoPackage (convert from GML) |
| Path | `data/raw/ancillary/elche_municipio.gpkg` |
| Licence | CC-BY 4.0 |
| Catalogue entry | `elche-municipio` in `data/catalogue.yaml` |

Used as fallback clip extent and context layer in the bulletin; not an
indicator input.

---

### UNESCO World Heritage Core and Buffer Zones

| Attribute | Value |
|-----------|-------|
| Description | Palmeral de Elche UNESCO WH site (list #930) |
| Files | `palmeral_unesco_core.gpkg`, `palmeral_unesco_buffer.gpkg` |
| Source | UNESCO WHC / Ajuntament d'Elx / Conselleria de Cultura (GVA) |
| Status | Not yet obtained; may need digitisation from nomination dossier |
| Licence | TBD — check UNESCO WHC terms of use |
| Catalogue entries | `palmeral-unesco-core`, `palmeral-unesco-buffer` |

These layers provide the management-zone context for the bulletin and
dashboard.  The pipeline runs without them, but the UNESCO boundary will
not appear on the map.

---

## Optional / deferred sources

### SMAP / SMOS Soil Moisture

Placeholder adapter classes exist in `palmeral/ingest/climate.py`
(`SMAPAdapter`, `SMOSAdapter`) but are not operational.  SMAP (~36 km,
~3-day revisit) and SMOS (~40 km, ~3-day revisit) are coarser than ERA5-Land
and would require EarthData or ESA account credentials.  Deferred to a later
phase once the ERA5-Land baseline is validated.

### Sentinel-1 SAR Backscatter

A SAR-derived soil moisture or canopy structure proxy from Sentinel-1 (C-band,
10 m resolution, ~6-day revisit) would provide higher spatial resolution than
any reanalysis product and would complement NDMI for water-stress detection.
Infrastructure exists in the STAC catalogue (`sentinel-1-grd`).  Deferred
because the ingest and calibration pipeline for SAR data requires significant
additional work.

### AEMET Station Data

AEMET (Spanish national meteorological service) provides daily station
observations via an open API (`opendata.aemet.es`).  The nearest station
to the Palmeral is Alicante-Elche airport (~15 km).  AEMET data could
replace ERA5-Land precipitation for months where the station is operational,
providing a higher-fidelity point observation.  Adapter planned for a later
phase; requires an AEMET API key (`AEMET_API_KEY` environment variable,
documented in `.env.example`).

---

## Licences and redistribution

| Source | Licence summary |
|--------|----------------|
| Sentinel-2 L2A | Free worldwide use, attribution required |
| Landsat 8/9 | Public domain (USGS), no restrictions |
| ERA5 / ERA5-Land | Free for research and operational use; cite ECMWF |
| CHIRPS | CC0 — no restrictions |
| IGN boundaries | CC-BY 4.0 — attribution required |
| Huerto polygons | **Unknown — verify before redistribution** |
| UNESCO boundaries | **Unknown — check UNESCO WHC terms** |
| Derived indicators | CC-BY 4.0 (inherits most restrictive input licence) |

Pipeline outputs (indicators, alerts, GeoJSON) are derived products.
They may be published under CC-BY 4.0 provided the Copernicus attribution
requirement is met (e.g., "Contains modified Copernicus Sentinel data").
Do not publish huerto-level outputs that include the polygon geometry until
the licence for the `huertos_palmeral.gpkg` layer is confirmed.
