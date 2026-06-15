# Limitations

What the Observatorio del Palmeral can and cannot reliably detect, and
explicit guidance on when field verification is required before acting on an
indicator value.

---

## What this platform is not

- **Not a ground-truth measurement system.** All indicators are derived from
  remote-sensing indices and reanalysis products.  They are proxies for
  biological and physical conditions, not direct measurements.

- **Not a regulatory or legal instrument.** Indicator values must not be used
  as the sole basis for enforcement actions, land-use decisions, tree removal
  orders, or insurance claims without independent field verification.

- **Not a real-time system.** The pipeline runs monthly.  Acute events (a
  single hot day, a disease outbreak, vandalism) that are resolved within
  a calendar month may not be detected at all.

- **Not validated against ground truth yet.** As of the initial release, no
  systematic comparison between indicator values and in-situ observations
  (e.g., leaf water potential, stomatal conductance, canopy temperature probes)
  has been performed.  Alert thresholds and indicator weights are ecologically
  informed initial estimates.  False-positive and false-negative rates are
  unknown.

---

## Spatial resolution limits vs. huerto size

### Sentinel-2 (optical): 10–20 m

At 10 m pixel size, a 10 × 10 m huerto contains roughly 1 pixel of NDVI
coverage.  Huertos smaller than ≈ 50 × 50 m (250 m²) have fewer than 5 valid
pixels, which is the `min_valid_pixels` threshold for NDVI in
`config/indicators.yaml`.  These huertos are flagged `is_reliable = False`
and have elevated uncertainty.

20 m bands (SWIR-1 for NDMI, Red Edge for NDRE) yield even fewer pixels per
huerto.  A 30 × 30 m huerto contains at most 2–3 SWIR pixels.

**Mixed-pixel effect:** pixels at huerto boundaries include partial
contributions from adjacent bare soil, roads, or other palm canopies.  For
small or irregularly shaped huertos, the zonal mean NDVI or NDMI can be
biased toward the surrounding land cover rather than the huerto interior.

### Landsat 8/9 (thermal): ~100 m effective

The Land Surface Temperature (LST) band has a native Thermal Infrared Sensor
(TIRS) resolution of ≈ 100 m, resampled by USGS to 30 m in the distributed
Level-2 product.  The true spatial detail is still ≈ 100 m.

Most huertos in the Palmeral are smaller than a single TIRS footprint.  A
100 m pixel covers an area that includes the target huerto, adjacent palms,
boundary walls, and possibly a road.  IET values for small huertos therefore
represent the thermal behaviour of a mixed area, not the huerto alone.

The `min_valid_pixels: lst: 1` setting in `config/indicators.yaml` allows
IET to be computed even for huertos with a single overlapping pixel, but the
`uncertainty` score is elevated accordingly.

**Do not use IET to compare individual huertos smaller than ~2500 m² (50 × 50 m).**
At that scale, LST differences between neighbouring huertos are not meaningful.

### ERA5-Land (climate): ~9 km

The ERA5-Land grid cell covering the Palmeral is approximately 9 × 9 km —
much larger than the entire grove (~5 × 3 km).  A single ERA5-Land cell
covers all huertos.  Precipitation and soil-moisture components of IEH are
therefore **identical for all huertos in any given month.**

Any apparent IEH difference between huertos is driven entirely by the spectral
inputs (NDMI, NDRE), not by climate.  The phrase "higher IEH in huerto X than
huerto Y due to regional drought" is always true to the same degree for both
huertos.

**Do not interpret IEH differences between neighbouring huertos as reflecting
locally different water availability.** They reflect differences in canopy
water content as detected by Sentinel-2.

---

## Cloud cover and data gaps

Elche has an average annual cloud cover of ≈ 20–25 %, but this is
unevenly distributed.  Winter months (November–February) see the most
cloud cover; summer months are nearly cloud-free.

**Consequences of cloud gaps:**

- When cloud cover exceeds the `max_cloud_cover` threshold (70 %) for all
  scenes in a given month, no composite is produced and no indicator is
  emitted for that period.  The indicator time-series will have a gap.

- When cloud cover is moderate, the monthly median composite is formed from
  fewer valid pixels per huerto.  This increases the `pixel_penalty` component
  of the uncertainty score.

- Residual cloud contamination that passes the SCL mask (thin cirrus, haze)
  depresses NDVI and NDMI values, producing artificially elevated IEH and
  depressed IVP.  The magnitude of this bias is typically 0.02–0.05 in NDVI
  for moderate haze, but can be larger for optically thick residual cloud.

**Do not interpret a single month's anomalously low IVP or high IEH during
a cloudy winter period as a reliable signal of vegetation stress.** Check
the `n_valid_pixels` and `uncertainty` columns before drawing conclusions.

---

## Relative, not absolute, nature of indices

NDVI, NDMI, NDRE, and LST are all dimensionless ratio indices or anomalies.
IVP, IEH, IET, and IEP are normalized scores derived from these indices.
They capture **relative** health status:

- A huerto with IVP = 0.70 is healthier *in relative terms* than one with
  IVP = 0.40, but neither value corresponds to a specific leaf area index,
  carbon fixation rate, or water use.

- Anomaly components compare each huerto to its own recent history.  A huerto
  that has been steadily declining for 5 years will have a near-neutral
  anomaly score because the baseline is recalculated every 36 months.
  Long-term structural decline is partially invisible to anomaly-based scoring.

- IEP status labels (good / watch / concern / critical) are thresholds applied
  to a normalized score.  A huerto labelled "concern" may be perfectly healthy
  if its NDVI is seasonally low (e.g., during hot summer senescence), or it
  may be genuinely stressed.  The label is a prioritization signal for field
  attention, not a diagnostic conclusion.

---

## Baseline cold-start period

Anomaly-based components require historical data:

| Component | Minimum history needed | Fallback behaviour |
|-----------|----------------------|-------------------|
| NDVI anomaly (IVP) | 12 months | Weight redistributed to NDVI level + NDMI; uncertainty elevated |
| LST temporal anomaly (IET) | 12 months | IET = spatial anomaly only (`fallback_spatial_weight = 1.0`) |
| Climate anomalies (IEH) | 5 years of 1991–2020 baseline | Anomaly not reported; climate weight redistributed |

In the first 12 months of operation, IVP is driven primarily by absolute NDVI
level and NDMI, with no historical context.  IET is driven by within-Palmeral
spatial differences rather than temporal trends.  Both indicators are valid and
useful in this period but lose the temporal signal that makes them most sensitive
to gradual change.

The baseline cold-start also means that **the first 3 years of data should be
treated as a calibration period**, not a fully operational monitoring record.
Indicator weights and thresholds should be revisited once ≥ 3 years of
continuous data are accumulated.

---

## Unvalidated alert thresholds

All alert trigger values in `config/indicators.yaml` are initial estimates:

| Alert | Threshold | Basis |
|-------|-----------|-------|
| Vegetation decline | IVP drop ≥ 0.10 over 3 months, slope < −0.03/month | Expert judgement |
| Thermal stress | IET ≥ 0.65 | Expert judgement |
| Moisture stress | IEH ≥ 0.60 | Expert judgement |
| Composite critical | IEP ≤ 0.35 | Expert judgement |

None of these thresholds have been validated against observed palm health
events (disease outbreaks, irrigation failures, heat damage).  Until
validation data is available, treat every alert as a hypothesis requiring
field confirmation.

**The platform intentionally does not suppress alerts on uncertain data**
(uncertainty ≥ 0.40).  Uncertain alerts are marked `needs_verification = True`
and ranked lower by `priority_score = severity × confidence`.  This means the
alert queue will include some low-confidence entries; field teams should
prioritise by `priority_score` and always check the `uncertainty` column.

---

## Huerto boundary data (critical dependency not yet resolved)

The pipeline requires an authoritative huerto polygon layer
(`data/raw/ancillary/huertos_palmeral.gpkg`) with a stable `huerto_id` per
orchard.  **This layer has not yet been obtained from the Ajuntament d'Elx.**

Until the authoritative layer is available:

- All production indicators and alerts are computed over a placeholder geometry.
- `huerto_id` values in outputs are synthetic (`HRT-0001`, …) and do not
  correspond to real orchard identifiers.
- Results cannot be meaningfully linked to management plans, ownership records,
  or PEPPA documentation.

Contact `urbanisme@elx.es` or the UNESCO site manager to request the PEPPA
GIS layer.

---

## LST product caveats

- **TIRS stray light correction:** Landsat 8 TIRS had a known stray-light
  artefact before the Collection 2 reprocessing.  The pipeline uses Collection
  2 Level-2, which includes the correction.  Pre-Collection 2 archive is not
  used and should not be mixed in without re-calibration.

- **Atmospheric correction:** The USGS Level-2 ST product applies an
  atmospheric correction using MODIS-derived atmospheric profiles.  On days
  when MODIS has cloud cover over the region, the atmospheric correction is
  based on interpolated values and may introduce biases of 1–3 °C in LST.

- **Emissivity assumption:** The USGS ST product applies a land cover–based
  emissivity model (ASTER GED).  Palm canopy emissivity may differ from the
  assumed value, introducing systematic LST biases.  The magnitude is likely
  < 1 °C for dense canopy but is uncharacterised for sparse or stressed palms.

---

## What "do not use for X" means in practice

| Statement | Concrete implication |
|-----------|---------------------|
| "Do not use as the sole basis for a tree-removal decision" | Indicator values can flag a huerto for inspection; the decision to remove a palm must be based on in-situ assessment by a qualified arborist |
| "Do not use for legal or regulatory enforcement" | IEP or alert status is inadmissible as standalone evidence in administrative or judicial proceedings |
| "Do not compare individual small huertos using IET" | LST resolution makes intra-Palmeral thermal comparisons unreliable at < 2500 m² |
| "Do not interpret a single month's low IVP in winter as vegetation stress" | Seasonal cloud cover and low sun angle can produce artefactual IVP dips; require at least 2 consecutive months with `is_reliable = True` before acting |
| "Do not publish outputs that include huerto geometry until the licence is confirmed" | The source of `huertos_palmeral.gpkg` may restrict redistribution |
| "Do not treat the 1991–2020 climate baseline as representative of current conditions" | Mediterranean climate is warming; the baseline includes cooler decades and the anomaly system may understate recent heat and drought trends |

---

## Summary of known divergences (code vs. documentation)

| Location | Description | Severity |
|----------|-------------|---------|
| `data/catalogue.yaml` → `processed-ieh-huerto` | Describes IEH layer as NDWI (B03/B08); actual IEH code uses NDMI (B08/B11) + NDRE | Low — no impact on indicator values; catalogue entry is stale |
| `data/catalogue.yaml` → `indicators.yaml` version | Catalogue version `"1.0"` and `indicators.yaml` version `"1.0"` are in sync as of 2026-06-14 | None |

---

*Last updated: 2026-06-15*
