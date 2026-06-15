# MVP — Observatorio del Palmeral de Elche

> v1 scope for a solo developer. Assumes ~3–4 months part-time.

## The single most important deliverable

A **public web dashboard** showing monthly Earth Observation indicators per *huerto* (plot unit), covering:
- NDVI (vegetation health proxy)
- LST anomaly (local surface temperature vs. baseline)
- Drought stress index (NDWI or equivalent)

Users can select a huerto, view a time-series chart, and read a plain-language summary. No login required.

---

## In scope for v1

| Area | What ships |
|---|---|
| Data ingestion | Automated monthly pull from Sentinel-2 (NDVI, NDWI) and Sentinel-3 or Landsat (LST) via Google Earth Engine or Copernicus Data Space |
| Spatial unit | ~200 huertos from the existing municipal GIS polygon layer (or best public approximation) |
| Processing | Per-huerto zonal statistics (mean, median, trend vs. rolling baseline) |
| Storage | Flat files (GeoParquet or GeoJSON + CSV) — no database in v1 |
| Dashboard | Static or server-side-rendered web page; map + chart + summary text |
| Alerts | Email or webhook notification when an indicator crosses a threshold (manual config, not UI-driven) |
| Hosting | Low-cost static hosting (Vercel, Netlify, or GitHub Pages) + a small compute job (GitHub Actions or cron) |

---

## Explicitly deferred (not v1)

- Citizen science / photo uploads
- User accounts, roles, or admin UI
- Real-time or near-real-time data (anything faster than monthly)
- Heritage/landscape change detection (requires more complex image analysis)
- Risk scoring or multi-factor alerts
- API for external consumers
- Mobile app
- Multi-language support (Spanish first, English later)
- Validation against ground-truth field data

---

## Key assumptions and uncertainties

- Sentinel-2 revisit time (~5 days) gives adequate monthly composites; cloud cover over Elche may reduce usable scenes — this needs to be tested.
- The Palmeral boundary and huerto polygon data are assumed to be publicly available from the Ajuntament d'Elx or the UNESCO management plan. If not, manual digitising is needed.
- This is a **decision-support tool**, not a certified measurement system. Indicator values carry uncertainty from sensor calibration, atmospheric correction, and spatial resolution. All outputs must be labelled accordingly.
- A solo developer cannot guarantee data continuity; a maintenance plan is needed before any official institutional use.
