"""
palmeral.indicators
===================
Compute per-huerto spectral, thermal, and composite indicators from monthly
composite COGs, then rank and export field-inspection alerts.

Spectral sub-indicators (intermediate products, written to data/processed/)
---------------------------------------------------------------------------
zonal       Shared zonal statistics helper (rasterstats wrapper).
timeseries  Long-format Parquet time-series I/O and rolling-baseline helpers.
ndvi        NDVI per huerto from Sentinel-2 composites.
ndwi        NDWI per huerto from Sentinel-2 composites.
lst         LST anomaly per huerto from Landsat 8/9 composites.

Composite indicators (final products, written to data/outputs/indicators/)
--------------------------------------------------------------------------
_formula       Shared scoring primitives (clip, normalize, weights, uncertainty).
vitality       IVP — Índice de Vitalidad del Palmeral   (NDVI + NDMI; higher = healthier)
water_stress   IEH — Índice de Estrés Hídrico           (NDMI + NDRE + climate; higher = stressed)
thermal_stress IET — Índice de Estrés Térmico           (LST spatial + temporal; higher = stressed)
composite      IEP — Índice de Estado del Palmeral       (IVP + IEH + IET; higher = better state)

Alerts (written to data/outputs/alerts/)
-----------------------------------------
alerts      Rank huertos by field-inspection priority based on IVP decline,
            high IEH, high IET, and low IEP.  Each alert carries severity,
            uncertainty, a why string, and a needs_verification flag.

Recommended processing order per month
---------------------------------------
1. palmeral-ingest-s2   (produces NDVI, NDMI, NDRE composite COGs)
2. palmeral-ingest-lst  (produces LST composite COG)
3. palmeral-ingest-climate  (produces precip + SM Parquet time-series)
4. palmeral-ndvi        (NDVI zonal stats Parquet)
5. palmeral-ndwi        (NDWI zonal stats Parquet)
6. palmeral-lst         (LST anomaly Parquet)
7. palmeral-vitality    (IVP → data/outputs/indicators/)
8. palmeral-water-stress (IEH → data/outputs/indicators/)
9. palmeral-thermal-stress (IET → data/outputs/indicators/)
10. palmeral-composite  (IEP → data/outputs/indicators/)
11. palmeral-alerts     (alerts → data/outputs/alerts/)

Output formats
--------------
GeoPackage  — monthly snapshot with geometry + all columns, EPSG:4326.
GeoJSON     — same content, for web/API delivery.
Parquet     — flat tabular, no geometry, for time-series analysis.
CSV         — alerts and priority zones tables for operator review.
"""
