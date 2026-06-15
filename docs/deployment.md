# Deployment guide

Three paths to deploy the Observatorio del Palmeral, ordered by cost and
operational complexity.  Choose based on what you need.

---

## Quick comparison

| | GitHub Pages | Small VPS / Fly.io / Render | Self-hosted (Docker) |
|---|---|---|---|
| **Cost** | Free | ~$5–20/mo | Hardware only |
| **Backend** | None (static) | Full FastAPI | Full FastAPI |
| **Map & indicators** | ✅ | ✅ | ✅ |
| **Time-series per huerto** | ✅ | ✅ | ✅ |
| **Alerts panel** | ✅ | ✅ | ✅ |
| **Citizen observations (write)** | ❌ | ✅ | ✅ |
| **Admin moderation** | ❌ | ✅ | ✅ |
| **Live API + Swagger docs** | ❌ | ✅ | ✅ |
| **Data freshness** | On push | On pipeline run | On pipeline run |
| **Setup time** | ~10 min | ~30–60 min | ~15 min |

---

## Option A — GitHub Pages (static, read-only)

Cheapest path.  No server, no backend, no ongoing cost.  The React dashboard
reads pre-exported JSON files that were committed to the repository or generated
by the CI workflow.

### What you lose

- **Citizen-science write features are not available.** `POST /api/observations`
  requires a live backend.  The observation FAB button is visible but shows an
  explanatory notice instead of the submission form.
- Data is only as fresh as the last time you ran `scripts/export_static.py` and
  pushed, or the last time the GitHub Actions workflow ran.
- The Swagger UI (`/docs`), ReDoc (`/redoc`), and the alerts CSV download link
  (`/api/downloads/…`) are not available.

### How to set up GitHub Pages

1. **Enable GitHub Pages** in the repo settings:
   - Go to `Settings → Pages`
   - Set **Source** to `GitHub Actions`

2. **Commit your data** (or leave empty for a demo).
   The `data/` directory is gitignored by default.  To publish real data, either:
   - Uncomment `data/outputs/` in `.gitignore` and commit the parquet/GeoPackage
     files; or
   - Add a CI step that downloads them from an S3 bucket / object store before
     the build runs.

3. **Push to `main`**.  The workflow at `.github/workflows/pages.yml`:
   - Runs `scripts/export_static.py` to convert parquets → JSON files under
     `frontend/public/data/`
   - Builds the Vite app with `VITE_STATIC_MODE=true` and
     `VITE_BASE_PATH=/<repo-name>/`
   - Deploys `frontend/dist/` to GitHub Pages

4. The site is live at `https://<your-user>.github.io/<repo-name>/`.

### Local preview of the static build

```bash
# 1. Export data files (requires: pip install pandas pyarrow pyyaml geopandas)
python scripts/export_static.py

# 2. Build with static mode flags
cd frontend
VITE_STATIC_MODE=true npm run build

# 3. Preview locally (Vite serves at http://localhost:4173)
npm run preview
```

### Environment variables (build time)

| Variable | Required | Description |
|----------|----------|-------------|
| `VITE_STATIC_MODE` | Yes | Must be `true` for static builds |
| `VITE_BASE_PATH` | GH Pages only | Set to `/<repo-name>/` for Pages sub-path |

---

## Option B — Small VPS / Fly.io / Render (full stack)

The full read+write stack: FastAPI backend + React frontend + SQLite for
observations.  Suitable for a production deployment with citizen-science features.

### Platform options

#### Fly.io (recommended for small deployments)

Fly.io gives you a persistent volume for the SQLite database and the data files,
and handles TLS automatically.

```bash
# Install the Fly CLI
curl -L https://fly.io/install.sh | sh

# Authenticate
fly auth login

# Create the app (first time only)
fly launch --no-deploy

# Create a persistent volume for data
fly volumes create palmeral_data --size 10  # 10 GB

# Set secrets
fly secrets set PALMERAL_ADMIN_TOKEN="$(python -c 'import secrets; print(secrets.token_hex(32))')"

# Deploy
fly deploy
```

You will need a `fly.toml` (see below) and the `Dockerfile` at the repo root.

<details>
<summary><code>fly.toml</code> example</summary>

```toml
app = "palmeral-observatorio"
primary_region = "mad"   # Madrid — closest to Elche

[build]
  dockerfile = "Dockerfile"

[env]
  PALMERAL_HOST = "0.0.0.0"
  PALMERAL_PORT = "8080"

[http_service]
  internal_port = 8080
  force_https = true
  auto_stop_machines = true
  auto_start_machines = true

[[mounts]]
  source = "palmeral_data"
  destination = "/app/data"

[[vm]]
  size = "shared-cpu-1x"   # ~$5/mo
```

</details>

#### Render

Render's free tier pauses after 15 min of inactivity (cold starts are slow).
Use a paid plan for a responsive API.

1. Connect your GitHub repo at https://render.com
2. Create a **Web Service** pointing to the `Dockerfile`
3. Set environment variables in the Render dashboard:

| Key | Value |
|-----|-------|
| `PALMERAL_ADMIN_TOKEN` | A long random string |
| `PALMERAL_DATA_ROOT` | `/app` |

4. Add a **Disk** at `/app/data` for persistent SQLite storage.

#### Small VPS (DigitalOcean, Hetzner, Linode, …)

Any VPS with Docker installed works:

```bash
# On the server
git clone https://github.com/YOUR_ORG/observatorio-palmeral-elche.git
cd observatorio-palmeral-elche
cp .env.example .env
# Edit .env: set PALMERAL_ADMIN_TOKEN

make up

# Optional: set up a reverse proxy (nginx, Caddy) for HTTPS + custom domain
```

Monthly cost: Hetzner CX22 (2 vCPU, 4 GB RAM) ≈ €4/mo; Caddy for HTTPS is free.

### Frontend on a CDN (optional)

For best performance, host the React frontend on a CDN (Netlify, Cloudflare
Pages) and point it at the backend API:

```bash
# In frontend/.env (or Netlify build environment):
VITE_API_BASE_URL=https://api.palmeral.example.com
```

Then set the CORS origin in your backend `.env`:
```
PALMERAL_CORS_ALLOW_ORIGINS=["https://palmeral.example.com"]
```

### Environment variables (runtime)

All backend variables are prefixed `PALMERAL_` and read from the environment
(or from `.env` in the Docker Compose setup).

| Variable | Default | Required | Description |
|----------|---------|----------|-------------|
| `PALMERAL_ADMIN_TOKEN` | `""` | **Yes** | Shared secret for `PATCH /api/observations/{id}`. Must be a long random string in any non-local deployment. Generate: `python -c "import secrets; print(secrets.token_hex(32))"` |
| `PALMERAL_DATA_ROOT` | repo root | No | Absolute path to the project root (must contain `data/` and `config/`). Set to `/app` in Docker. |
| `PALMERAL_HOST` | `0.0.0.0` | No | Uvicorn bind address. |
| `PALMERAL_PORT` | `8000` | No | Uvicorn listen port. |
| `PALMERAL_CORS_ALLOW_ORIGINS` | `["*"]` | No | JSON list of allowed CORS origins. Restrict to your frontend domain in production. |

### External pipeline credentials (not needed for the API)

The following are only required when running the monthly EO data-acquisition
pipeline, not for serving the API or the dashboard.

| Credential | How to configure |
|------------|-----------------|
| Google Earth Engine | `earthengine authenticate` on the host; mount `~/.config/earthengine/` into the container |
| Copernicus CDS (ERA5) | Create `~/.cdsapirc` (see [CDS docs](https://cds.climate.copernicus.eu/api-how-to)). No env var. |
| AEMET API key | Set `AEMET_API_KEY` in `.env` |

**Never commit any credential to the repository.**

---

## Option C — Local Docker (development and demo)

See the main `README.md` → *Run locally with Docker*.  This option is also
suitable for a LAN-facing demo (e.g., at a conference or field workshop)
where the Pi or laptop is the server.

---

## All environment variables — one place

### Frontend (build time)

| Variable | Default | Description |
|----------|---------|-------------|
| `VITE_API_BASE_URL` | `""` | Backend URL. Empty = use Vite proxy in dev / nginx proxy in Docker. |
| `VITE_STATIC_MODE` | `false` | `true` = static mode (no backend). Disables write features. |
| `VITE_BASE_PATH` | `/` | Vite deployment base path. Set to `/<repo-name>/` for GitHub Pages. |

### Backend (runtime)

| Variable | Default | Required | Description |
|----------|---------|----------|-------------|
| `PALMERAL_ADMIN_TOKEN` | `""` | **Yes** | Admin moderation secret |
| `PALMERAL_DATA_ROOT` | repo root | No | Project root containing `data/` and `config/` |
| `PALMERAL_HOST` | `0.0.0.0` | No | Uvicorn bind address |
| `PALMERAL_PORT` | `8000` | No | Uvicorn listen port |
| `PALMERAL_CORS_ALLOW_ORIGINS` | `["*"]` | No | JSON list of CORS origins |

### Docker Compose host ports

| Variable | Default | Description |
|----------|---------|-------------|
| `PALMERAL_FRONTEND_PORT` | `3000` | Host port → nginx frontend |
| `PALMERAL_API_PORT` | `8000` | Host port → backend (only when `ports:` block is uncommented) |

### External pipeline credentials (not in `.env`)

| Credential | How to configure |
|------------|-----------------|
| GEE project | `GEE_PROJECT=<id>` + mount `~/.config/earthengine/` |
| CDS API (ERA5) | Mount `~/.cdsapirc` into container |
| AEMET API key | `AEMET_API_KEY=<key>` in `.env` |

---

## Choosing a path

```
Do you need citizen-science write features?
├── No  → Option A (GitHub Pages) — free, zero maintenance
└── Yes → Do you have a server or cloud account?
           ├── Yes → Option B (Fly.io / Render / VPS) — ~€5–20/mo
           └── No  → Option C (Local Docker) — laptop or LAN only
```
