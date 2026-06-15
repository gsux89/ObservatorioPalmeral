# Indicators — Reference Sheet

> Observatorio del Palmeral de Elche · `palmeral/indicators/`  
> All scores are in **[0, 1]** unless otherwise stated.  
> Formula constants live in `config/indicators.yaml`; never in source code.

---

## Table of Contents

1. [IVP — Índice de Vitalidad del Palmeral](#ivp--índice-de-vitalidad-del-palmeral)
2. [IEH — Índice de Estrés Hídrico](#ieh--índice-de-estrés-hídrico)
3. [IET — Índice de Estrés Térmico](#iet--índice-de-estrés-térmico)
4. [IEP — Índice de Estado del Palmeral](#iep--índice-de-estado-del-palmeral-top-level-composite)
5. [Common Output Columns](#common-output-columns)
6. [Quality and Uncertainty](#quality-and-uncertainty)
7. [Threshold Calibration Notes](#threshold-calibration-notes)
8. [Formula Change Log](#formula-change-log)

---

## IVP — Índice de Vitalidad del Palmeral

**Module:** `palmeral/indicators/vitality.py`  
**Direction:** Higher = healthier canopy (0 = dead/absent, 1 = maximum vigour)  
**Cadence:** Monthly, per huerto  
**Sensor:** Sentinel-2 (10 m / 20 m, resampled to 10 m)

### What it measures

IVP combines three complementary signals of photosynthetic and foliar health:

| Component | Signal | Physical meaning |
|-----------|--------|-----------------|
| NDVI level | Absolute greenness | Current photosynthetic activity |
| NDVI anomaly | Month-over-month change vs. 36-month rolling baseline | Trend relative to this huerto's own history |
| NDMI | Leaf water content (B08 − B11) | Canopy hydration status |

The NDVI anomaly component is suppressed (weight redistributed) until at least 12 months of history are available, because an anomaly computed from fewer than 12 observations is unreliable.

### Formula

```
ndvi_level_score  = clip((NDVI − ndvi_min)  / (ndvi_max  − ndvi_min),  0, 1)
ndvi_anomaly_score = clip(Δ_NDVI / (2 · anomaly_scale) + 0.5,          0, 1)
ndmi_score        = clip((NDMI − ndmi_min)  / (ndmi_max  − ndmi_min),  0, 1)

IVP = w_ndvi_level · ndvi_level_score
    + w_ndvi_anomaly · ndvi_anomaly_score
    + w_ndmi · ndmi_score
```

Where Δ_NDVI is the current NDVI minus its 36-month rolling baseline mean (shift(1) prevents look-ahead bias).

### Default weights and thresholds

| Parameter | Value | Meaning |
|-----------|-------|---------|
| `ndvi_level` weight | 0.40 | Raw greenness — primary signal |
| `ndvi_anomaly` weight | 0.35 | Historical context |
| `ndmi` weight | 0.25 | Leaf water content |
| `ndvi_min` | 0.10 | Below → bare soil / near-dead palm |
| `ndvi_max` | 0.85 | Above → saturated vegetation |
| `ndvi_anomaly_scale` | 0.15 | ±1 σ of monthly variability |
| `ndmi_min` | −0.20 | Severely desiccated |
| `ndmi_max` | +0.50 | Fully hydrated canopy |

### Interpretation

| IVP range | Plain-language label |
|-----------|---------------------|
| 0.80 – 1.00 | Excellent vigour |
| 0.60 – 0.80 | Good — within normal range |
| 0.40 – 0.60 | Moderate — monitor |
| 0.20 – 0.40 | Stressed — field inspection recommended |
| 0.00 – 0.20 | Critical — likely senescence or loss |

### Known limitations

- NDVI saturates above ~0.85 in dense canopy; IVP effectively plateaus for the healthiest palms.
- In winter months, low sun angle increases shadow fraction and depresses NDVI ~5–10%; interpret IVP seasonally.
- The anomaly component is neutral (0.5) for the first 12 months — IVP in that period reflects only NDVI level and NDMI.

---

## IEH — Índice de Estrés Hídrico

**Module:** `palmeral/indicators/water_stress.py`  
**Direction:** Higher = more water stress (0 = well-watered, 1 = severe drought)  
**Cadence:** Monthly, per huerto (spectral) + AOI-wide (climate context)  
**Sensors:** Sentinel-2 (per huerto) + ERA5-Land / CHIRPS (regional context, ~9 km / ~5 km)

### What it measures

IEH fuses two per-huerto spectral proxies with two regional climate context layers:

| Component | Signal | Direction |
|-----------|--------|-----------|
| NDMI | Leaf water content | Inverted: low NDMI → high stress |
| NDRE | Red-edge chlorophyll (early drought marker) | Inverted: low NDRE → high stress |
| Precipitation anomaly | Monthly rainfall vs. 1991–2020 climatology | Negative anomaly (deficit) → stress |
| Soil moisture anomaly | ERA5-Land swvl1 vs. climatology | Negative anomaly → stress |

**Important:** precipitation and soil-moisture anomalies are AOI-wide context layers, not per-huerto measurements. All huertos in the Palmeral receive the same climate score component. Individual huerto scores differ only through their spectral signals (NDMI, NDRE).

### Formula

```
ndmi_stress   = 1 − clip((NDMI − ndmi_min)   / (ndmi_max  − ndmi_min),  0, 1)
ndre_stress   = 1 − clip((NDRE − ndre_min)   / (ndre_max  − ndre_min),  0, 1)
precip_stress = clip(−Δ_precip / precip_scale,                           0, 1)
sm_stress     = clip(−Δ_sm     / sm_scale,                               0, 1)

IEH = w_ndmi   · ndmi_stress
    + w_ndre   · ndre_stress
    + w_precip · precip_stress
    + w_sm     · sm_stress
```

Note the sign convention: a **negative** precipitation or soil-moisture anomaly (deficit) produces **positive** stress. A surplus does not produce negative stress — it clips to 0.

### Default weights and thresholds

| Parameter | Value | Meaning |
|-----------|-------|---------|
| `ndmi` weight | 0.30 | Direct leaf water signal |
| `ndre` weight | 0.20 | Early drought marker |
| `precip_anomaly` weight | 0.30 | Regional precipitation deficit |
| `sm_anomaly` weight | 0.20 | Regional soil moisture deficit |
| `ndmi_min` | −0.20 | Severely desiccated |
| `ndmi_max` | +0.50 | Fully hydrated |
| `ndre_min` | −0.10 | Severe chlorophyll/water stress |
| `ndre_max` | +0.40 | Maximum chlorophyll content |
| `precip_anomaly_scale` | 25 mm | One dry month's rainfall missing → full stress |
| `sm_anomaly_scale` | 0.05 m³/m³ | ±1 σ of site moisture variability |

### Climate source fallback

When climate inputs (precip, SM) are unavailable:
- If `redistribute_missing_climate: true` (default), the combined 50% climate weight is redistributed proportionally to NDMI (60%) and NDRE (40%).
- The uncertainty score rises to reflect the missing inputs.

To disable fallback and return `NaN` when climate data is missing, set `redistribute_missing_climate: false` in `config/indicators.yaml`.

### Spatial resolution note

ERA5-Land cells (~9 km) and CHIRPS cells (~5 km) are coarser than the Palmeral's ~5 × 3 km extent. The entire grove typically falls within 1–2 ERA5-Land cells and 2–4 CHIRPS cells. These products provide regional meteorological context, not point observations. Do not interpret climate-driven IEH differences between neighbouring huertos as locally meaningful.

### Interpretation

| IEH range | Plain-language label |
|-----------|---------------------|
| 0.00 – 0.20 | No detectable water stress |
| 0.20 – 0.40 | Mild stress — normal for dry season |
| 0.40 – 0.60 | Moderate stress — monitor irrigation |
| 0.60 – 0.80 | High stress — field inspection recommended |
| 0.80 – 1.00 | Severe stress — risk of irreversible damage |

---

## IET — Índice de Estrés Térmico

**Module:** `palmeral/indicators/thermal_stress.py`  
**Direction:** Higher = more thermal stress (0 = cooler than AOI mean / history, 1 = severely overheated)  
**Cadence:** Monthly, per huerto  
**Sensor:** Landsat 8/9 TIRS (resampled from ~100 m to 30 m)

### What it measures

IET identifies huertos that are anomalously hot relative to (a) their spatial peers within the Palmeral in the current period, and (b) their own historical temperature for the same calendar month.

| Component | Signal | Direction |
|-----------|--------|-----------|
| Spatial anomaly | LST huerto − mean(LST all huertos) this month | Positive → hotter than peers |
| Temporal anomaly | LST huerto − this huerto's 36-month rolling baseline for this calendar month | Positive → hotter than own history |

The temporal anomaly re-uses the `value` column from `palmeral/indicators/lst.py` (pre-computed and stored in Parquet); the spatial anomaly is computed fresh each period from the current LST distribution across all huertos.

### Formula

```
lst_spatial_anom  = LST_huerto − mean(LST_all_valid_huertos)   [°C, current period]
lst_temporal_anom = LST_huerto − baseline_mean_this_month       [°C, from lst.py Parquet]

spatial_score  = clip(lst_spatial_anom  / spatial_scale,  0, 1)
temporal_score = clip(lst_temporal_anom / temporal_scale, 0, 1)

IET = w_spatial · spatial_score + w_temporal · temporal_score
```

Note: both scores are **one-sided** (clipped at 0). A huerto that is cooler than average does not receive a negative stress penalty; it simply scores 0 on that component.

### Fallback when temporal baseline is unavailable

If fewer than 12 months of LST history exist for a huerto, the temporal anomaly is unavailable. In this case:

```
IET = fallback_spatial_weight · spatial_score   (= 1.0 · spatial_score by default)
```

The uncertainty score reflects that the temporal component was suppressed.

### Default weights and thresholds

| Parameter | Value | Meaning |
|-----------|-------|---------|
| `lst_spatial` weight | 0.40 | Relative to AOI peers this month |
| `lst_temporal` weight | 0.60 | Relative to own history |
| `lst_spatial_scale` | 3.0 °C | ±1 σ within the Palmeral on a clear summer day |
| `lst_temporal_scale` | 2.0 °C | Year-to-year month-to-month variability |
| `fallback_spatial_weight` | 1.0 | IET = spatial only until 12 months of history |
| `temporal_baseline_window` | 36 months | Rolling window for baseline |
| `temporal_baseline_min_periods` | 12 months | Minimum before temporal score is trusted |

### Interpretation

| IET range | Plain-language label |
|-----------|---------------------|
| 0.00 – 0.20 | Cool — no thermal stress |
| 0.20 – 0.40 | Slightly warm — normal variation |
| 0.40 – 0.60 | Warm — monitor during heat events |
| 0.60 – 0.80 | Hot — urban heat island effect or reduced canopy |
| 0.80 – 1.00 | Critically hot — risk of heat stress damage |

### Landsat resolution caveat

Landsat TIRS thermal data has a native resolution of ~100 m (resampled to 30 m for geometric consistency with the multispectral bands). Small huertos (< 900 m²) may be represented by a single 30 m pixel. IET for these huertos has higher uncertainty and should be interpreted with caution. The `min_valid_pixels: lst: 1` threshold and `all_touched: true` rasterisation ensure that even the smallest huertos receive a measurement, but the uncertainty score will reflect the low pixel count.

The AOI mean used for spatial anomalies is computed from all huertos with ≥ 1 valid LST pixel; huertos entirely masked by cloud or shadow are excluded from the reference mean.

---

## IEP — Índice de Estado del Palmeral (top-level composite)

**Module:** `palmeral/indicators/composite.py`  
**Direction:** Higher = better grove state (0 = critical failure, 1 = thriving)  
**Cadence:** Monthly, per huerto  
**Inputs:** IVP, IEH, IET (must be computed first)

### What it measures

IEP is the single top-level status indicator for each huerto.  It combines
IVP (vitality), IEH (water stress), and IET (thermal stress) into one score
that captures overall grove health.

| Component | Raw direction | Contribution to IEP |
|-----------|--------------|----------------------|
| IVP | Higher = healthier | Direct (IVP contributes as-is) |
| IEH | Higher = more stressed | Inverted: 1 − IEH |
| IET | Higher = hotter | Inverted: 1 − IET |

### Formula

```
IEP = w_ivp · IVP + w_ieh · (1 − IEH) + w_iet · (1 − IET)
```

### Default weights

| Component | Weight | Rationale |
|-----------|--------|-----------|
| IVP | 0.40 | Vitality is the primary grove-health signal |
| IEH | 0.35 | Water stress dominates in this arid Mediterranean site |
| IET | 0.25 | Thermal stress secondary but ecologically relevant |

### Uncertainty propagation

```
uncertainty = clip(max(u_IVP, u_IEH, u_IET) + missing_weight × 0.80, 0, 1)
```

The maximum of component uncertainties is used — not the mean.  A single
cloud-masked component makes the composite uncertain; averaging would hide this.

### Status classes

| Status | IEP range | Recommended action |
|--------|-----------|-------------------|
| good | ≥ 0.70 | No action; continue monthly monitoring |
| watch | ≥ 0.50 | Within normal range; monitor trend |
| concern | ≥ 0.30 | Degraded; schedule field inspection |
| critical | < 0.30 | Failing; field response required |

### Note on precipitation

Precipitation anomaly is not a standalone IEP indicator — it is one of four
inputs to IEH (weight 0.30).  Weights and thresholds for precipitation
normalisation live under `water_stress.thresholds.precip_*` in
`config/indicators.yaml`.

---

## Common Output Columns

All indicator GeoPackages (EPSG:4326) written to `data/outputs/indicators/` share this schema:

| Column | Type | Description |
|--------|------|-------------|
| `unit_id` | str | Huerto identifier (from `huertos_palmeral.gpkg`) |
| `period` | str | `YYYY-MM` — the observation month |
| `indicator_code` | str | `IVP`, `IEH`, or `IET` |
| `value` | float | Composite score in [0, 1] |
| `value_normalized` | float | Same as `value` (reserved for future rescaling) |
| `uncertainty` | float | Quality penalty in [0, 1]; 0 = fully reliable |
| `is_reliable` | bool | True when `uncertainty < 0.4` |
| `computed_at` | datetime | UTC timestamp of computation |
| `geometry` | geometry | Huerto polygon (EPSG:4326) |

Indicator-specific component scores are also included (e.g., `s_ndvi_level`, `s_ndmi`, `s_spatial`, `s_temporal`) to allow auditability.

---

## Quality and Uncertainty

### Uncertainty model

Each indicator reports an `uncertainty` score in [0, 1]:

```
missing_penalty = (sum of weights for missing components) × 0.80
pixel_penalty   = max(0, 1 − n_valid_pixels / min_valid_pixels) × 0.20
uncertainty     = clip(missing_penalty + pixel_penalty, 0, 1)
```

Two independent sources of uncertainty are combined:

1. **Missing-input penalty** — proportional to the total weight of components that could not be computed (e.g., cloud-masked, no history). A component worth 30% of the score that is missing contributes `0.30 × 0.80 = 0.24` to uncertainty.

2. **Pixel-coverage penalty** — rises linearly as fewer valid (non-masked) pixels are available. At `n_valid_pixels = 0`, the full pixel penalty of 0.20 applies.

The penalty constants (0.80 and 0.20) are defined in `palmeral/indicators/_formula.py` and are intentionally not in `config/indicators.yaml` — they are internal plumbing, not domain thresholds.

### Reliability flag

`is_reliable = uncertainty < 0.40`

A huerto's indicator is considered unreliable when more than ~50% of its weighted inputs are missing, or when pixel coverage is very low. Unreliable records are written to the output files but should be excluded from ranking, alerting, or display in production dashboards.

### Weight redistribution

When a component is unavailable, its weight is not simply dropped — it is redistributed proportionally among the remaining available components. This keeps the composite score in [0, 1] and avoids systematic downward bias when one input is missing. The uncertainty score captures how much weight was redistributed.

Example: if NDVI anomaly (w=0.35) is unavailable, NDVI level (w=0.40) and NDMI (w=0.25) are rescaled to 0.615 and 0.385 respectively. The missing-input penalty is `0.35 × 0.80 = 0.28`.

---

## Threshold Calibration Notes

The thresholds in `config/indicators.yaml` are ecological estimates calibrated for:
- **Species:** *Phoenix dactylifera* (date palm)
- **Climate zone:** Mediterranean arid/semi-arid (BSk/BWk transition, Elche)
- **Baseline period:** 1991–2020 (WMO standard)

These values are initial estimates based on literature and expert judgement. They should be **revised after at least 3 full years of continuous observations** are available for the Palmeral de Elche. In particular:

- `ndvi_anomaly_scale`: empirical σ of monthly NDVI variability for this grove — recalibrate from observed Parquet data.
- `lst_spatial_scale` / `lst_temporal_scale`: empirical LST spread within the AOI — refine from accumulated LST Parquet.
- `precip_anomaly_scale`: currently set at ~1 dry month's average rainfall (23 mm); revisit against observed drought responses.
- `sm_anomaly_scale`: literature value for arid Spain; cross-check against in-situ sensors if deployed.

To validate that all weights sum to 1.0 after any edit:

```bash
python -m palmeral.indicators._formula --validate
```

---

## Known code–catalogue divergence

The entry `processed-ieh-huerto` in `data/catalogue.yaml` describes the IEH
intermediate layer as "NDWI per huerto, using bands B03 and B08" — the McFeeters
(1996) Green/NIR water index.  The actual IEH formula in
`palmeral/indicators/water_stress.py` uses **NDMI (B08−B11)** and **NDRE
(B08−B05)** as spectral inputs — not NDWI.

`palmeral.indicators.ndwi` does compute McFeeters NDWI as a standalone
monitoring layer stored at `data/processed/ndwi/`.  That layer is not
currently wired into any composite indicator.

**Impact:** none on indicator values — the code is correct.  The catalogue
entry is stale and should be updated to reference NDMI + NDRE when the pipeline
is put into operation.

---

## Formula Change Log

| Date | Indicator | Change | Reason |
|------|-----------|--------|--------|
| 2026-06-14 | All | Initial formulas established | First implementation |
| *(future)* | IVP | Recalibrate `ndvi_anomaly_scale` | After 36 months of data |
| *(future)* | IEH | Add AEMET per-huerto precip disaggregation | When AEMET gridded product available |
| *(future)* | IET | Add Sentinel-1 backscatter thermal proxy | When S1 ingest module implemented |
