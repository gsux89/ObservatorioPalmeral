# Modules — Observatorio del Palmeral de Elche

> Seven conceptual modules. Each is a domain of monitoring, not necessarily a separate codebase.
> "Now" = v1 MVP. "Later" = post-launch, when there are real users and validated data.

---

## 1. Vegetation Health

**Purpose:** Track the photosynthetic activity and canopy condition of palm stands per huerto over time.

**Key inputs:** Sentinel-2 multispectral imagery (bands B4, B8, B11, B12); huerto polygon layer.

**Key outputs:** Monthly NDVI composite per huerto; deviation from 3-year rolling baseline; trend direction (improving / stable / declining).

| Now | Later |
|---|---|
| Monthly NDVI mean per huerto | Canopy cover fraction; species-specific indices |
| Baseline deviation flag | Phenology curves; anomaly attribution |
| Time-series chart in dashboard | Integration with field survey data |

---

## 2. Water / Drought Stress

**Purpose:** Estimate water availability and drought stress in vegetation and soil, critical for a heritage palm grove in a semi-arid climate.

**Key inputs:** Sentinel-2 (NDWI, NDMI); ERA5 or AEMET precipitation data; optionally SMAP soil moisture.

**Key outputs:** Monthly NDWI per huerto; drought stress flag; precipitation anomaly context.

| Now | Later |
|---|---|
| NDWI composite per huerto | Soil moisture integration (SMAP/Sentinel-1 SAR) |
| Drought flag when NDWI drops below threshold | Irrigation demand estimation |
| Precipitation anomaly (from public reanalysis) | Groundwater correlation |

---

## 3. Urban Heat

**Purpose:** Identify huertos experiencing abnormal surface temperatures, which compound drought and threaten palm health in a warming urban fringe.

**Key inputs:** Landsat 8/9 Band 10 (LST) or Sentinel-3 SLSTR; ERA5 air temperature for context.

**Key outputs:** Monthly mean LST per huerto; anomaly vs. city-wide baseline; heat island intensity estimate.

| Now | Later |
|---|---|
| Monthly LST per huerto | Night-time LST (urban heat island effect) |
| Anomaly vs. 3-year baseline | Cooling benefit quantification |
| Simple heat-risk flag | Microclimate modelling |

**Note:** Landsat LST has 30 m resolution; Sentinel-3 is ~1 km. For small huertos, Landsat is preferred but has a 16-day revisit. This is a known data quality trade-off.

---

## 4. Heritage / Landscape Integrity

**Purpose:** Detect structural changes to the Palmeral landscape — loss of tree cover, encroachment, infrastructure change — that may threaten its UNESCO Outstanding Universal Value.

**Key inputs:** Sentinel-2 or Planet (if accessible) time-series; historical aerial photography; huerto boundaries.

**Key outputs:** Change detection alerts (significant NDVI drop or land-cover shift within a huerto boundary); before/after image comparison.

| Now | Later |
|---|---|
| Large NDVI drop alert (>20% in one month) as proxy for major loss | Pixel-level land-cover classification |
| — | Encroachment detection at boundary |
| — | Multi-decadal historical comparison |

**Uncertainty:** EO cannot reliably distinguish palm loss from temporary pruning, shadow effects, or sensor artefacts. Alerts here require field verification.

---

## 5. Risk / Alerts

**Purpose:** Aggregate signals from other modules into actionable notifications for municipal technicians and palmereros.

**Key inputs:** Outputs from modules 1–4; user-configured thresholds.

**Key outputs:** Monthly summary report; per-huerto risk level (green / amber / red); email/webhook notification when threshold crossed.

| Now | Later |
|---|---|
| Rule-based threshold alerts (e.g. NDVI < X, LST anomaly > Y) | Multi-factor composite risk score |
| Email notification (manual config, no UI) | In-app notification centre |
| Monthly summary email to a mailing list | SMS gateway integration for palmereros |

---

## 6. Citizen Science

**Purpose:** Allow residents and palmereros to contribute ground observations that can contextualise or validate EO indicators.

**Key inputs:** User-submitted photos, notes, and location pins.

**Key outputs:** Geotagged observation log per huerto; observations linked to indicator anomalies for future validation.

| Now | Later |
|---|---|
| — (fully deferred) | Photo upload with GPS tag |
| — | Structured observation form (water access, visible damage, pest sign) |
| — | Moderation workflow; link to EO anomaly |

**Why deferred:** Requires user accounts, moderation, and storage — disproportionate scope for v1 with an unproven user base.

---

## 7. Public Dashboard

**Purpose:** The primary user-facing surface. Makes all indicator outputs accessible without technical knowledge.

**Key inputs:** Processed indicator data from all active modules; huerto polygon GeoJSON.

**Key outputs:** Interactive map; per-huerto detail page (charts, summaries, data quality flags); downloadable data.

| Now | Later |
|---|---|
| Map with huerto polygons coloured by current status | Comparison tool (huerto A vs. B) |
| Time-series chart per indicator per huerto | Custom date range selection |
| Plain-language monthly summary | Multilingual support (Spanish → English → Valencian) |
| Data gap indicators (missing months flagged) | Embeddable widget for third-party sites |
| Download current month CSV | Full historical data export |

---

## Cross-cutting decisions (all modules)

- All outputs carry a **data quality label** (cloud cover %, missing scenes).
- All indicators are **estimates from remote sensing**, not in-situ measurements. This must be visible in every view.
- Modules share a single spatial unit: the huerto polygon. Consistency matters more than precision in v1.
- Processing runs **monthly** in v1. Faster cadence is technically possible but operationally untested.
