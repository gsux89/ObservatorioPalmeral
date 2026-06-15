# Methodology

> Observatorio del Palmeral de Elche · `palmeral/` pipeline
> This document covers the complete EO processing chain, composite-indicator
> formulas, and the alert-ranking methodology with its known limitations.

---

## Table of Contents

1. [Overview](#overview)
2. [Scene Selection and Cloud Masking](#scene-selection-and-cloud-masking)
3. [Monthly Compositing](#monthly-compositing)
4. [Zonal Statistics](#zonal-statistics)
5. [Baseline Computation](#baseline-computation)
6. [Composite Indicators](#composite-indicators)
7. [IEP — Top-level Composite](#iep--top-level-composite)
8. [Alert Methodology](#alert-methodology)
9. [Limitations](#limitations)

---

## Overview

The pipeline runs monthly on a fixed calendar schedule.  Each month:

1. Sentinel-2 L2A and Landsat 8/9 C2 L2 scenes are selected for the AOI.
2. Per-band reflectance composites (cloud-free median) are built as COGs.
3. Zonal statistics are computed per huerto polygon from each composite.
4. Anomaly detection runs against a rolling 36-month baseline.
5. Component indicators (IVP, IEH, IET) are scored and written to GeoPackage + Parquet.
6. The top-level composite (IEP) combines the three component indicators.
7. Alerts are evaluated and ranked for field inspection.

All intermediate and output files follow the naming convention in
`docs/data-sources/naming-conventions.md`.  All formula magic numbers live in
`config/indicators.yaml` — none are hardcoded in Python.

---

## Scene Selection and Cloud Masking

**Sentinel-2 L2A**: Scenes are selected from the Copernicus Data Space
Ecosystem (CDSE) or Google Earth Engine (GEE) using the AOI bounding box.
Cloud masking uses the Scene Classification Layer (SCL): pixels classified as
cloud, cloud shadow, or snow (SCL values 3, 8, 9, 10, 11) are masked before
compositing.

**Landsat 8/9 C2 L2**: The QA_PIXEL band is used for cloud/shadow masking
(bits 1, 3, 4, 5).  Thermal band ST_B10 is converted to Kelvin (scale × 0.00341802 + 149.0)
and then to Celsius (K − 273.15).

**Minimum scene requirement**: At least 1 valid (cloud-free) pixel per huerto
is required for a period to contribute to the composite.  Months with 0 valid
pixels for a huerto contribute elevated uncertainty to the composite indicator.

---

## Monthly Compositing

For each calendar month, all valid pixels from all scenes within the month are
composited using the **median** across-time.  The median is robust to residual
cloud contamination that passes the mask and to temporary surface changes
(e.g., irrigation ponding).

Output: one COG per variable per month at the composite CRS (EPSG:25830 for
processing; EPSG:4326 for web delivery).

---

## Zonal Statistics

Zonal statistics are computed per huerto using `rasterstats.zonal_stats()` with
a custom median aggregator.  The raster is read in the composite CRS
(EPSG:25830); huerto polygons are reprojected if needed.

Statistics computed per huerto per period: mean, median, std, min, max,
n_valid_pixels, n_total_pixels.

The `n_valid_pixels` count drives the pixel-coverage penalty in the uncertainty
model (see `config/indicators.yaml` and `palmeral/indicators/_formula.py`).

---

## Baseline Computation

Rolling baselines use a **36-month trailing window** with a minimum of
**12 valid periods** before the baseline is considered reliable.  The current
period is always excluded from its own baseline (shift(1)) to prevent
data-leakage bias.

Anomaly = current_value − baseline_mean

The baseline is computed per huerto (for IVP anomaly, LST temporal anomaly)
or per AOI (for precipitation and soil-moisture anomalies from ERA5-Land /
CHIRPS).

---

## Composite Indicators

See `docs/indicators/README.md` for the per-indicator formulas, weights,
and thresholds.  Brief summary:

| Indicator | Direction | Inputs |
|-----------|-----------|--------|
| IVP | Higher = healthier | NDVI level + anomaly + NDMI |
| IEH | Higher = more stressed | NDMI + NDRE + precip anomaly + SM anomaly |
| IET | Higher = hotter | LST spatial anomaly + temporal anomaly |

---

## IEP — Top-level Composite

**Module**: `palmeral/indicators/composite.py`  
**Direction**: Higher = better grove state [0, 1]  
**Formula**:

```
IEP = w_ivp · IVP + w_ieh · (1 − IEH) + w_iet · (1 − IET)
```

IEH and IET are stress indicators (higher = worse); they are inverted before
combination so all components point in the same health direction.

**Default weights** (from `config/indicators.yaml`):

| Component | Weight | Rationale |
|-----------|--------|-----------|
| IVP | 0.40 | Vitality is the primary grove-health signal |
| IEH | 0.35 | Water stress dominates in this arid Mediterranean site |
| IET | 0.25 | Thermal stress secondary but ecologically relevant |

**Weight redistribution**: when a component indicator is unavailable for a
huerto in a given period (no Parquet file or all NaN), its weight is
redistributed proportionally among available components.  The uncertainty
score captures the missing weight.

**Uncertainty propagation**:

```
max_u       = max(u_IVP, u_IEH, u_IET)
missing_pen = Σ(w_k for missing components) × 0.80
uncertainty = clip(max_u + missing_pen, 0, 1)
```

The **maximum** is taken rather than the mean so that a single heavily
cloud-masked component (high uncertainty) makes the composite unreliable —
averaging would wash out the signal.

**Status classes**:

| Status | IEP range | Recommended action |
|--------|-----------|-------------------|
| good | ≥ 0.70 | No action; continue monthly monitoring |
| watch | ≥ 0.50 | Within normal range; monitor trend |
| concern | ≥ 0.30 | Degraded; schedule field inspection this month |
| critical | < 0.30 | Failing; field response required immediately |

---

## Alert Methodology

**Module**: `palmeral/indicators/alerts.py`  
**Output directory**: `data/outputs/alerts/`

### Alert types

Four independent alert conditions are evaluated per huerto per month:

#### VEGETATION_DECLINE

Detects sustained decline in IVP (vitality) over the last N months.

Two independent triggers are checked — either is sufficient to fire the alert:

1. **Cumulative drop**: total IVP drop over the look-back window ≥ `min_drop`
   (default 0.10) AND current IVP < IVP at start of window.
2. **Regression slope**: linear slope of IVP over the window <
   `slope_threshold` (default −0.03 IVP/month).

Using both triggers reduces false negatives: a slow steady decline may not
reach the cumulative threshold in the window but will exceed the slope
threshold; a sudden single-month crash will exceed the cumulative threshold but
may show a non-monotone slope.

A unit must have at least `min_reliable_periods` (default 2) periods where
`is_reliable = True` before a trend alert is issued — sparse or very noisy
time-series are excluded.

**Severity**: `clip(total_drop / max_drop_for_full_severity, 0, 1)` where
`max_drop_for_full_severity = 0.30` (configurable).

#### THERMAL_STRESS

Fires when the current IET ≥ `iet_threshold` (default 0.65).

Single-period, no trend analysis required.

**Severity**: `clip((IET − threshold) / (1 − threshold), 0, 1)`.

#### MOISTURE_STRESS

Fires when the current IEH ≥ `ieh_threshold` (default 0.60).

Single-period check.

**Severity**: `clip((IEH − threshold) / (1 − threshold), 0, 1)`.

#### COMPOSITE_CRITICAL

Fires when the current IEP ≤ `iep_threshold` (default 0.35).

Acts as a catch-all for huertos that are simultaneously impacted across
multiple indicators (the composite IEP absorbs co-occurring stress signals
that may individually fall below alert thresholds).

**Severity**: `clip((threshold − IEP) / threshold, 0, 1)`.

### Uncertainty guard

Every alert inherits the `uncertainty` of the underlying indicator (or the
maximum component uncertainty for composite-driven alerts).

When `uncertainty ≥ uncertainty_threshold` (default 0.40):
- `needs_verification = True`
- The `why` string includes an explicit `DATA QUALITY NOTE` sentence.
- The alert is **not suppressed** — field verification is an appropriate
  response to data uncertainty.
- The alert ranks **lower** because `priority_score = severity × confidence`
  and `confidence = 1 − uncertainty`.

This guards against automated over-response to cloud-dominated months while
ensuring operations teams know which alerts need physical confirmation.

### Ranking

Priority score for each alert:

```
priority_score = severity × (1 − uncertainty)
```

Alerts are sorted by `priority_score` descending.  Multiple alert types can
fire for the same huerto in the same month; all are included in the full alert
table.

The **priority zones** output (`priority_zones_{period}.csv`) collapses to one
row per huerto, showing:
- Highest-priority alert type
- All alert types that fired (`|`-separated)
- Maximum priority score across all alerts for this huerto
- Whether any alert for this unit needs verification
- Rank (1 = highest priority for field inspection)

### Output files

| File | Description |
|------|-------------|
| `alerts_{period}.gpkg` | All alerts joined to huerto geometry (EPSG:4326) |
| `alerts_{period}.geojson` | Same, for web/API delivery |
| `alerts_{period}.csv` | Flat table: one row per alert (multiple per huerto possible) |
| `priority_zones_{period}.csv` | One row per huerto, ranked by priority_score |

### Alert columns

| Column | Type | Description |
|--------|------|-------------|
| `unit_id` | str | Huerto identifier |
| `period` | str | Reference month (YYYY-MM) |
| `alert_type` | str | VEGETATION_DECLINE / THERMAL_STRESS / MOISTURE_STRESS / COMPOSITE_CRITICAL |
| `severity` | float | 0–1; how far the value exceeded the threshold |
| `uncertainty` | float | 0–1; inherited from underlying indicator |
| `confidence` | float | = 1 − uncertainty |
| `priority_score` | float | = severity × confidence; used for ranking |
| `needs_verification` | bool | True when uncertainty ≥ uncertainty_threshold |
| `why` | str | Human-readable explanation including threshold values and evidence |
| `evidence_json` | str | JSON object with key metric values that triggered the alert |
| `computed_at` | datetime | UTC timestamp of computation |

---

## Limitations

### Sensor limitations

- **Spatial resolution mismatch**: IVP and IEH use Sentinel-2 (10–20 m);
  IET uses Landsat (resampled 30 m, true 100 m thermal).  Small huertos
  (< 900 m²) may be represented by a single Landsat pixel in IET.  The IEP
  composite inherits this spatial inconsistency.

- **ERA5-Land and CHIRPS spatial resolution**: Climate context layers are
  ~9 km (ERA5-Land) and ~5 km (CHIRPS), much coarser than the Palmeral AOI
  (~5 × 3 km).  Climate components of IEH shift all huertos uniformly;
  inter-huerto IEH differences are driven entirely by spectral signals.

- **Cloud contamination**: Mediterranean arid climates typically have low cloud
  fraction, but winter months (November–February) see reduced data quality.
  Periods with cloud cover > 80% over the AOI produce uncertain indicators and
  should be interpreted with caution.

### Algorithm limitations

- **Alert look-back window**: VEGETATION_DECLINE uses a fixed 3-month window.
  A huerto with pre-existing long-term decline that predates the archive will
  not be flagged until the archive accumulates 3 processed periods.

- **Single-period stress alerts**: THERMAL_STRESS and MOISTURE_STRESS fire on
  a single month's data.  A genuine heat or drought event will produce a
  justified alert, but so will a cloud contamination artefact (one reason the
  uncertainty guard is important).

- **Trend direction only**: VEGETATION_DECLINE only flags sustained decline,
  not sustained improvement.  Recovery detection is not currently implemented.

- **Baseline cold-start period**: Anomaly-based components (NDVI anomaly, LST
  temporal anomaly) require 12 months of history before they are considered
  reliable.  In the first year of operations, IVP is driven primarily by NDVI
  level and NDMI; IET is driven primarily by spatial anomaly.

### Threshold calibration

All thresholds in `config/indicators.yaml` are ecological estimates calibrated
for *Phoenix dactylifera* in a Mediterranean arid/semi-arid climate and should
be revised after at least 3 full years of continuous observations are available.

The alert thresholds (IET ≥ 0.65, IEH ≥ 0.60, IEP ≤ 0.35) have not yet been
validated against ground-truth field inspections.  False-positive rates are
unknown.  During initial operations, treat all alerts as hypotheses requiring
field confirmation, especially those with `needs_verification = True`.

---

*Last updated: 2026-06-14*
