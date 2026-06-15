import type {
  AlertsApiResponse,
  GeoJSONFeatureCollection,
  HealthResponse,
  IndicatorCode,
  IndicatorListResponse,
  LayerDetailVector,
  LayerSummary,
  ObservationRecord,
  ObservationSubmit,
  TimeSeriesResponse,
} from './types';

// ── Mode selection ─────────────────────────────────────────────────────────────
//
// VITE_STATIC_MODE=true  → fetch pre-exported JSON files from /data/ (no backend)
//                          Set by the GitHub Pages / Netlify build.
// VITE_STATIC_MODE unset → call the live FastAPI backend (default).
//
const STATIC_MODE = import.meta.env.VITE_STATIC_MODE === 'true';

// import.meta.env.BASE_URL is set by Vite to '/' locally and to
// '/<repo-name>/' on GitHub Pages (via VITE_BASE_PATH in the workflow).
// Prefix all static file paths with it so relative assets resolve correctly.
const STATIC_BASE = import.meta.env.BASE_URL.replace(/\/$/, '');

// ── Live-API helpers ──────────────────────────────────────────────────────────

// Empty string → use Vite proxy in dev; full URL in production.
const API_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? '';

async function get<T>(path: string): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`);
  if (!res.ok) {
    throw new Error(`API ${path} returned ${res.status} ${res.statusText}`);
  }
  return res.json() as Promise<T>;
}

async function post<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const text = await res.text().catch(() => res.statusText);
    throw new Error(`API ${path} returned ${res.status}: ${text}`);
  }
  return res.json() as Promise<T>;
}

// ── Static-file helpers ───────────────────────────────────────────────────────

async function getStatic<T>(relativePath: string): Promise<T> {
  const url = `${STATIC_BASE}/data/${relativePath}`;
  const res = await fetch(url);
  if (!res.ok) {
    throw new Error(`Static ${url} returned ${res.status}`);
  }
  return res.json() as Promise<T>;
}

function sanitiseUnitId(uid: string): string {
  return uid.replace(/[^A-Za-z0-9._-]/g, '_');
}

// ── Unified API surface ────────────────────────────────────────────────────────

export const api = {
  health: (): Promise<HealthResponse> =>
    STATIC_MODE
      ? getStatic<HealthResponse>('health.json')
      : get<HealthResponse>('/health'),

  layers: (_availableOnly = false): Promise<LayerSummary[]> =>
    STATIC_MODE
      ? getStatic<LayerSummary[]>('layers.json')
      : get<LayerSummary[]>(
          `/api/layers${_availableOnly ? '?available_only=true' : ''}`
        ),

  indicatorLayer: (code: IndicatorCode, period: string): Promise<LayerDetailVector> =>
    STATIC_MODE
      ? getStatic<LayerDetailVector>(`indicators/${code}_${period}.json`)
      : get<LayerDetailVector>(`/api/layers/indicators/${code}/${period}`),

  catalogLayer: (
    id: string,
    period?: string
  ): Promise<LayerDetailVector | { type: string; note: string }> =>
    STATIC_MODE
      ? getStatic<LayerDetailVector | { type: string; note: string }>(
          `layers/${id}.json`
        )
      : get<LayerDetailVector | { type: string; note: string }>(
          `/api/layers/${id}${period ? `?period=${period}` : ''}`
        ),

  indicatorRecords: (
    code: IndicatorCode,
    period: string,
    limit = 5000
  ): Promise<IndicatorListResponse> =>
    STATIC_MODE
      ? getStatic<IndicatorListResponse>(`records/${code}_${period}.json`)
      : get<IndicatorListResponse>(
          `/api/indicators?indicator_code=${code}&period=${period}&limit=${limit}`
        ),

  timeseries: (unitId: string, code: IndicatorCode): Promise<TimeSeriesResponse> =>
    STATIC_MODE
      ? getStatic<TimeSeriesResponse>(
          `timeseries/${sanitiseUnitId(unitId)}_${code}.json`
        )
      : get<TimeSeriesResponse>(
          `/api/timeseries?unit_id=${encodeURIComponent(unitId)}&indicator_code=${code}`
        ),

  alerts: (period?: string | null, limit = 100): Promise<AlertsApiResponse> => {
    if (STATIC_MODE) {
      const file = period ? `${period}.json` : 'latest.json';
      return getStatic<AlertsApiResponse>(`alerts/${file}`);
    }
    return get<AlertsApiResponse>(
      `/api/alerts${period ? `?period=${period}` : ''}${
        limit !== 100 ? `${period ? '&' : '?'}limit=${limit}` : ''
      }`
    );
  },

  submitObservation: (data: ObservationSubmit): Promise<ObservationRecord> => {
    if (STATIC_MODE) {
      return Promise.reject(
        new Error(
          'La versión estática no admite el envío de observaciones. ' +
            'Para las funciones de ciencia ciudadana despliega el backend ' +
            '(Docker / Fly.io / Render). Ver docs/deployment.md.'
        )
      );
    }
    return post<ObservationRecord>('/api/observations', data);
  },

  observationLayer: (): Promise<GeoJSONFeatureCollection> =>
    STATIC_MODE
      ? getStatic<GeoJSONFeatureCollection>('observations-layer.geojson')
      : get<GeoJSONFeatureCollection>('/api/observations/map-layer'),
};

// Type-guard used in App.tsx when fetching catalogue layer data
export function isLayerDetailVector(
  v: LayerDetailVector | { type: string; note: string }
): v is LayerDetailVector {
  return v.type === 'geojson' && 'geojson' in v;
}

export type { GeoJSONFeatureCollection };
