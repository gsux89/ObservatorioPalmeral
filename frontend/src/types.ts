// ── Indicator codes ───────────────────────────────────────────────────────────

export type IndicatorCode = 'IVP' | 'IEH' | 'IET' | 'IEP';

// ── API response shapes ───────────────────────────────────────────────────────

export interface LayerSummary {
  id: string;
  title: string;
  description: string;
  type: 'geojson' | 'cog' | 'parquet' | 'unknown';
  indicator_codes: IndicatorCode[];
  period: string | null;
  period_range: { first: string; last: string } | null;
  available: boolean;
  path_hint: string | null;
  source: string | null;
  cadence: string | null;
  license: string | null;
}

export interface HealthResponse {
  status: 'ok' | 'degraded';
  api_version: string;
  data_root: string;
  indicators_index: Partial<Record<IndicatorCode, string[]>>;
  latest_period: string | null;
  total_units_latest: number | null;
  alerts_latest_period: string | null;
}

// ── GeoJSON ───────────────────────────────────────────────────────────────────

export interface GeoJSONFeature {
  type: 'Feature';
  geometry: unknown;
  properties: Record<string, unknown>;
}

export interface GeoJSONFeatureCollection {
  type: 'FeatureCollection';
  features: GeoJSONFeature[];
}

// Properties on indicator feature polygons
export interface IndicatorProperties {
  unit_id: string;
  unit_type: string;
  indicator_code: IndicatorCode;
  period: string;
  value: number | null;
  value_normalized: number | null;
  uncertainty: number | null;
  is_reliable: boolean | null;
  status: string | null;
  computed_at: string | null;
}

export interface LayerDetailVector {
  id: string;
  title: string;
  type: 'geojson';
  period: string | null;
  feature_count: number;
  crs: string;
  geojson: GeoJSONFeatureCollection;
}

// ── Indicator flat records (from /api/indicators) ─────────────────────────────

export interface IndicatorRecord {
  unit_id: string;
  unit_type: string;
  indicator_code: IndicatorCode;
  period: string;
  value: number | null;
  value_normalized: number | null;
  uncertainty: number | null;
  is_reliable: boolean | null;
}

export interface IndicatorListResponse {
  total: number;
  limit: number;
  offset: number;
  items: IndicatorRecord[];
  filters_applied: Record<string, unknown>;
}

// ── Time series ───────────────────────────────────────────────────────────────

export interface TimeSeriesPoint {
  period: string;
  value: number | null;
  value_normalized: number | null;
  uncertainty: number | null;
  is_reliable: boolean | null;
}

export interface TimeSeriesResponse {
  unit_id: string;
  indicator_code: IndicatorCode;
  points: TimeSeriesPoint[];
  periods_count: number;
  start: string | null;
  end: string | null;
}

// ── AOI summary stat (derived in App) ────────────────────────────────────────

export interface AoiStat {
  mean: number | null;
  uncertainty: number | null;
  trend: number | null;
}

// ── Alerts ────────────────────────────────────────────────────────────────────

export interface AlertRecord {
  unit_id: string;
  period: string;
  alert_type: string;
  severity: number;
  uncertainty: number;
  confidence: number;
  priority_score: number;
  needs_verification: boolean;
  why: string;
  evidence: Record<string, unknown>;
  n_alerts: number;
  alert_types: string;
  computed_at: string | null;
}

export interface AlertsApiResponse {
  period: string | null;
  total: number;
  available_periods: string[];
  items: AlertRecord[];
}

// ── Citizen observations ───────────────────────────────────────────────────────

export interface ObservationSubmit {
  lat: number;
  lon: number;
  category: string;
  description: string;
  photo_ref?: string;
}

export interface ObservationRecord {
  id: string;
  lat: number;
  lon: number;
  huerto_id: string | null;
  category: string;
  description: string;
  photo_ref: string | null;
  status: string;
  rejection_reason: string | null;
  created_at: string;
  reviewed_at: string | null;
}
