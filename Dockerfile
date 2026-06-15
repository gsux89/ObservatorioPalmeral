# Observatorio del Palmeral — backend (FastAPI + geospatial stack)
#
# Multi-stage build:
#   builder  – installs all Python deps (needs GDAL/GEOS/PROJ headers)
#   runtime  – copies the venv; ships only the shared libraries
#
# On Linux x86_64, rasterio/shapely/pyproj manylinux wheels bundle GDAL/GEOS/PROJ
# so the runtime system-lib install is mostly a safety net for ARM64 hosts.

# ── Stage 1: builder ──────────────────────────────────────────────────────────
FROM python:3.12-slim AS builder

# Build-time system deps (GDAL dev headers needed when manylinux wheels are
# unavailable, e.g. on ARM64 / Apple Silicon)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    gcc \
    g++ \
    libgdal-dev \
    gdal-bin \
    libgeos-dev \
    libproj-dev \
    libspatialindex-dev \
    pkg-config \
    && rm -rf /var/lib/apt/lists/*

# Isolated venv so the runtime stage can copy it cleanly
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

WORKDIR /build
# Copy only what pip needs to resolve deps (cache-friendly layer)
COPY pyproject.toml README.md ./
COPY palmeral/ palmeral/

RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir .

# ── Stage 2: runtime ──────────────────────────────────────────────────────────
FROM python:3.12-slim AS runtime

# GDAL/GEOS/PROJ runtime shared libraries (no headers, no build tools)
# Package names are Debian Bookworm (python:3.12-slim base) — adjust for newer
# distro releases if the build fails with "Package not found".
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgdal32 \
    libgeos-c1v5 \
    libproj25 \
    libspatialindex6 \
    && rm -rf /var/lib/apt/lists/*

# Copy the fully-installed venv from the builder stage
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Runtime defaults — all overridable via docker-compose environment / .env
ENV PALMERAL_DATA_ROOT=/app \
    PALMERAL_HOST=0.0.0.0 \
    PALMERAL_PORT=8000 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Bake the config directory into the image.
# Users who need custom indicator weights can override with a volume mount:
#   volumes:
#     - ./my-config:/app/config
COPY config/ config/

# /app/data is the data root (outputs/, observations.db, catalogue.yaml …).
# Mount the host data/ folder here so the API reads precomputed outputs.
VOLUME ["/app/data"]

EXPOSE 8000

# Drop to a non-root user for defence-in-depth
RUN useradd --no-create-home --shell /bin/false --uid 1001 palmeral && \
    chown -R palmeral:palmeral /app
USER palmeral

HEALTHCHECK --interval=30s --timeout=10s --retries=3 --start-period=15s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')" \
    2>/dev/null || exit 1

CMD ["palmeral-api"]
