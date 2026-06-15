# Observatorio del Palmeral — Frontend

Vite + React + TypeScript dashboard with a MapLibre GL JS map.

## Requirements

- Node.js 20+
- The `palmeral-api` backend running on `http://localhost:8000`

## Setup

```bash
cp .env.example .env     # adjust VITE_API_BASE_URL if needed
npm install
npm run dev              # dev server on http://localhost:5173
```

In development the Vite server proxies `/api` and `/health` to `http://localhost:8000`,
so leave `VITE_API_BASE_URL` empty in `.env`.

## Production build

```bash
npm run build            # output in dist/
npm run preview          # serve the build locally
```

Set `VITE_API_BASE_URL=https://your-api-domain.com` before building for production.

## Basemap

The map uses [OpenFreeMap](https://openfreemap.org/) (`liberty` style) —
completely free, no API key required.  Attribution is shown automatically
by MapLibre GL JS.

To switch to a different basemap style (MapTiler, Stadia, etc.), edit
`BASEMAP_STYLE` in `src/components/MapView.tsx`.

## Key dependencies

| Package | Purpose |
|---|---|
| `maplibre-gl` | WebGL map renderer |
| `react` / `react-dom` | UI framework |
| `vite` | Dev server + bundler |
