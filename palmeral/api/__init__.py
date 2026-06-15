"""
palmeral.api
============
Read-only FastAPI application serving precomputed EO artifacts for the
Observatorio del Palmeral de Elche (UNESCO palm grove, Elche, Spain).

Architecture (ADR-002)
-----------------------
All spatial analysis and indicator computation runs offline in a monthly batch
job.  This API serves only flat-file artifacts — it performs no EO processing,
no spatial queries, and no database joins at request time.

Modules
-------
app.py          FastAPI application factory, CORS, lifespan, all route handlers.
repository.py   Thin data-access layer (scan data/outputs/, read Parquets and
                GeoPackages, load catalogue YAML).  Replace this module to swap
                storage backends without touching routes.
schemas.py      Pydantic v2 response schemas + Settings (pydantic-settings).

Running the server
------------------
Development::

    uvicorn palmeral.api.app:app --reload --host 0.0.0.0 --port 8000

Production::

    palmeral-api                         # uses PALMERAL_HOST / PALMERAL_PORT
    PALMERAL_PORT=9000 palmeral-api

Interactive docs::

    http://localhost:8000/docs           # Swagger UI
    http://localhost:8000/redoc          # ReDoc

Endpoints
---------
GET /health                              — API status + indicator index
GET /api/indicators                      — query all indicator records
GET /api/indicators/{unit_id}            — full history for one huerto
GET /api/layers                          — layer catalogue (geojson + cog)
GET /api/layers/indicators/{CODE}/{YYYY-MM}  — GeoJSON for one indicator period
GET /api/layers/{catalogue_id}           — GeoJSON or COG metadata from catalogue

Environment variables (prefix PALMERAL_)
-----------------------------------------
PALMERAL_HOST              bind address (default: 0.0.0.0)
PALMERAL_PORT              listen port  (default: 8000)
PALMERAL_DATA_ROOT         project root (default: two levels up from this file)
PALMERAL_CORS_ALLOW_ORIGINS  JSON list of origins (default: ["*"])
"""

# app instance lives in palmeral.api.app — import it directly when needed.
# uvicorn targets "palmeral.api.app:app" so no re-export is needed here.
