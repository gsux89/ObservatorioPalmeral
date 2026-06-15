# Naming Conventions — Observatorio del Palmeral de Elche

> These conventions apply to every file produced or consumed by the pipeline.
> Consistency here prevents silent errors when scripts glob for expected filenames.

---

## File naming rule

```
{variable}_{source}_{cadence}_{period}_{unit}[_{version}].{ext}
```

All components are lowercase, separated by underscores.  No spaces, no hyphens
inside components (hyphens appear only inside source codes where established).

### Components

| Component | Values | Notes |
|---|---|---|
| `variable` | `ndvi`, `ndwi`, `lst`, `precip`, `t2m`, `spatial_units`, … | The measured or derived quantity |
| `source` | `s2`, `l8`, `l9`, `l89`, `era5`, `catastro`, `ign` | Abbreviated EO or dataset source (see table below) |
| `cadence` | `monthly`, `annual`, `static` | `static` for layers with no time dimension |
| `period` | `YYYY-MM`, `YYYY`, `static` | ISO 8601; use `static` for timeless files |
| `unit` | `huerto`, `grid100m`, `scene`, `municipio` | Spatial aggregation unit |
| `version` *(optional)* | `v2`, `v3`, … | Omit for the first run; add when reprocessing overwrites a period |
| `ext` | `gpkg`, `parquet`, `tif`, `geojson`, `json`, `csv` | Lowercase always |

### Source abbreviations

| Abbreviation | Dataset |
|---|---|
| `s2` | Sentinel-2 L2A (Copernicus) |
| `l8` | Landsat 8 Collection 2 L2 (USGS) |
| `l9` | Landsat 9 Collection 2 L2 (USGS) |
| `l89` | Landsat 8 + 9 blended composite |
| `era5` | ERA5 reanalysis (ECMWF via Copernicus CDS) |
| `ign` | IGN España (boundaries, cartography) |
| `catastro` | Sede Electrónica del Catastro |
| `ajuntament` | Ajuntament d'Elx (huerto polygons) |
| `derived` | Computed from multiple sources (e.g. stress composite) |

---

## Concrete examples

### Processed indicator files (data/processed/)

```
ndvi_s2_monthly_2024-06_huerto.gpkg
ndvi_s2_monthly_2024-06_huerto_v2.gpkg     ← reprocessed after cloud fix
ndwi_s2_monthly_2024-06_huerto.gpkg
lst_l89_monthly_2024-06_huerto.gpkg
lst_l89_monthly_2024-06_grid100m.gpkg
precip_era5_monthly_2024-06_huerto.gpkg
```

### Long-format time-series (data/processed/timeseries/)

```
timeseries_ndvi_s2_monthly_huerto.parquet   ← all months, no period in name
timeseries_ndwi_s2_monthly_huerto.parquet
timeseries_lst_l89_monthly_huerto.parquet
```

### API-ready output files (data/outputs/)

```
data/outputs/geojson/huertos_2024-06.geojson
data/outputs/json/HRT-0042_2024-06.json
data/outputs/meta/coverage_2024-06.json
```

### Raw scene files (data/raw/) — created by palmeral.ingest

```
data/raw/sentinel2/2024-06/S2B_MSIL2A_20240612T105619_…_B04.tif
data/raw/landsat/2024-06/LC09_L2SP_199033_20240618_…_ST_B10.tif
```

### Ancillary files (data/raw/ancillary/) — see data/raw/README.md

```
huertos_palmeral.gpkg
elche_municipio.gpkg
palmeral_unesco_core.gpkg
palmeral_unesco_buffer.gpkg
parcelas_catastro.gpkg
```

Ancillary files do **not** follow the variable/source/period pattern because
they are static reference layers, not derived products.

---

## Indicator codes

These four codes identify the monitoring indicators across all file names,
API responses, and dashboard labels.

| Code | Full name (ES) | Proxy variable | Source |
|---|---|---|---|
| **IVP** | Índice de Vitalidad de la Palmera | NDVI | Sentinel-2 |
| **IEH** | Índice de Estrés Hídrico | NDWI | Sentinel-2 |
| **IET** | Índice de Estrés Térmico | LST anomaly vs. baseline | Landsat 8/9 |
| **IEP** | Índice de Estrés de Precipitación | Precipitation anomaly vs. ERA5 mean | ERA5 |

Indicator codes appear in:
- `IndicatorCode` enum in `palmeral/schemas.py`
- `indicator_codes` field in `data/catalogue.yaml`
- Dashboard labels and API JSON keys

---

## CRS suffix convention

Files in `data/raw/` and `data/processed/` are always in the **analysis CRS**
(EPSG:25830, ETRS89 / UTM zone 30N).  No suffix is added.

Files in `data/outputs/` that have been reprojected to WGS 84 for web delivery
carry a `_4326` suffix **before** the extension:

```
huertos_2024-06_4326.geojson        ← web delivery CRS
huertos_2024-06.gpkg                ← analysis CRS, no suffix
```

No other CRS should appear in pipeline outputs.  If a third-party source file
arrives in a different CRS (EPSG:4258, EPSG:23030, etc.) it must be reprojected
to EPSG:25830 immediately on ingestion and the original kept as-is in `data/raw/`.

---

## Rules summary

1. **Always lowercase.** `NDVI_S2` is wrong; `ndvi_s2` is correct.
2. **Period is ISO 8601.** `2024-6` is wrong; `2024-06` is correct.
3. **No suffix = EPSG:25830.** `_4326` suffix means WGS 84 web output only.
4. **Version suffix only on rewrites.** If a file for the same period is
   reprocessed, add `_v2`. Never delete the `_v1` file until the new one is
   validated.
5. **Time-series Parquet files omit the period.** They span all months; the
   period is a column inside the file, not in the filename.
6. **Ancillary files are exempt.** They use plain descriptive names; no
   variable/source/period structure is needed.
