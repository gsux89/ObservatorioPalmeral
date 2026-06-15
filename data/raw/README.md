# data/raw/ — Immutable EO inputs and ancillary boundary files

Files in this directory are **never edited after download**.
EO scenes (Sentinel-2, Landsat) are gitignored due to size.
Ancillary boundary files in `ancillary/` may be tracked in git **only if their
licence explicitly permits redistribution** — verify before committing.

---

## Required ancillary files

Place all files under `data/raw/ancillary/`.  GeoPackage (`.gpkg`) is preferred;
GeoJSON and Shapefile are also accepted.

### 1. Huerto polygons — `huertos_palmeral.gpkg` ★ CRITICAL

Individual orchard polygon layer.  This is the primary spatial unit for all
indicator computation.  Every indicator table joins on `huerto_id`.

| Field | Description |
|---|---|
| `huerto_id` (or equivalent) | Stable unique identifier per orchard |
| geometry | Polygon or MultiPolygon |

**Suggested sources:**
- **Ajuntament d'Elx** — Oficina de Gestió Urbanística / Àrea de Patrimoni.
  Contact: urbanisme@elx.es or the UNESCO site manager.
- **Plan Especial de Protección del Palmeral (PEPPA)** — GIS annexes (ask the
  municipal archive or the Conselleria de Cultura, Generalitat Valenciana).
- **SIGPAC** — agricultural parcel registry may contain orchard boundaries:
  https://sigpac.mapa.gob.es/ (filter by municipality 03-065-0-0000).
  SIGPAC does not preserve individual huerto boundaries — use only as fallback.

If none of the above is available, contact the UNESCO Palmeral de Elche
management body directly.

---

### 2. Municipal boundary — `elche_municipio.gpkg`

Polygon of the Elche / Elx municipality.  Used for context and as a fallback
clip extent when heritage boundaries are unavailable.

**Suggested sources:**
- **IGN Centro de Descargas** (free, CC-BY 4.0):
  https://centrodedescargas.cnig.es/CentroDescargas/
  Product: "Líneas límite municipales" → `municipios_etrs89_recintos.zip`
  Filter by INE municipality code **03065** (Elche).
- **CartoCiudad** boundary layer (also IGN, same licence).

---

### 3. UNESCO core zone — `palmeral_unesco_core.gpkg`

Polygon of the UNESCO World Heritage designated core zone (Zona núcleo).

**Suggested sources:**
- **UNESCO World Heritage GIS data** — site #930:
  https://whc.unesco.org/en/list/930/
  (Download link may require registration; check the "Documents" tab.)
- **Plan Especial de Protección del Palmeral** — boundary digitised from the
  official plan document (available from Ajuntament d'Elx or the Generalitat
  Valenciana culture portal).
- **MITERD** — Ministerio para la Transición Ecológica heritage spatial data.

---

### 4. UNESCO buffer zone — `palmeral_unesco_buffer.gpkg` (optional)

Buffer zone polygon surrounding the core zone.  Sometimes merged with the core
zone in a single file; may need to be digitised from the nomination dossier.

**Suggested sources:** same as core zone above.

If unavailable, the pipeline skips this layer without error.

---

### 5. Cadastral parcels — `parcelas_catastro.gpkg` (optional)

Cadastral parcel polygons for cross-referencing huerto boundaries with
administrative records.

**Suggested sources:**
- **Sede Electrónica del Catastro** — INSPIRE GML download (open, non-commercial):
  https://www.sedecatastro.gob.es/ → Descargas → INSPIRE → CadastralParcel
  Municipality code: **03065** (Elche).
- Convert the INSPIRE GML to GeoPackage with GDAL:
  ```
  ogr2ogr -f GPKG parcelas_catastro.gpkg CP.CadastralParcel.gml
  ```

---

## EO scene directories

These directories are created automatically by `palmeral.ingest` and are
gitignored.  Do not place manual files here.

```
data/raw/sentinel2/    — Sentinel-2 L2A scenes (COG .tif)
data/raw/landsat/      — Landsat 8/9 Collection 2 L2 scenes (COG .tif)
```

---

## Licence reminder

Before committing any ancillary file to git, check its licence:

| Source | Licence | Git-trackable? |
|---|---|---|
| IGN / CartoCiudad | CC-BY 4.0 | Yes, with attribution |
| Catastro INSPIRE | Open, non-commercial only | Verify — may restrict redistribution |
| Ajuntament d'Elx | Contact for terms | Only with explicit permission |
| UNESCO GIS data | Check WHC terms of use | Usually non-commercial only |
| Sentinel / Landsat | Copernicus / USGS open | Yes (data, not raw scenes) |
