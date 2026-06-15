import { useRef, useEffect, useState } from 'react';
import maplibregl from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import type { GeoJSONFeatureCollection } from '../api';
import type { IndicatorCode } from '../types';
import { buildFillColorExpression } from '../colorRamp';
import './MapView.css';

/**
 * OpenFreeMap liberty style — free, no API key required.
 * Attribution is shown automatically by MapLibre via the style JSON.
 * To use a different provider (MapTiler, Stadia, etc.) replace this URL.
 */
const BASEMAP_STYLE =
  'https://tiles.openfreemap.org/styles/liberty';

/** Elche city centre — the Palmeral is just east of here */
const PALMERAL_CENTER: [number, number] = [-0.6989, 38.2694];
const PALMERAL_ZOOM = 14;

const INDICATOR_SOURCE = 'palmeral-indicators';
const INDICATOR_FILL = 'palmeral-indicators-fill';
const INDICATOR_OUTLINE = 'palmeral-indicators-outline';
const CATALOG_SOURCE_PREFIX = 'catalog-';
const CATALOG_FILL_PREFIX = 'catalog-fill-';
const CATALOG_OUTLINE_PREFIX = 'catalog-outline-';

// Catalog layer paint (distinct from indicator colours)
const CATALOG_FILL_COLOR = 'rgba(99, 102, 241, 0.25)';
const CATALOG_OUTLINE_COLOR = '#4338ca';

const OBS_SOURCE = 'obs-source';
const OBS_CIRCLES = 'obs-circles';

// MapLibre match expression: ['match', ['get', 'category'], k1, c1, k2, c2, ..., default]
const OBS_CATEGORY_MATCH_EXPR = [
  'match', ['get', 'category'],
  'dead_palm',        '#7c3aed',
  'pest',             '#dc2626',
  'drought_sign',     '#d97706',
  'vandalism',        '#374151',
  'irrigation_issue', '#2563eb',
  'damage',           '#ea580c',
  'healthy',          '#16a34a',
  'flooding',         '#0891b2',
  '#6b7280',  // other / default
] as unknown as maplibregl.ExpressionSpecification;

interface Props {
  indicatorGeoJSON: GeoJSONFeatureCollection | null;
  selectedCode: IndicatorCode;
  catalogGeoJSONs: Record<string, GeoJSONFeatureCollection>;
  visibleCatalogIds: string[];
  onHuertoClick?: (unitId: string, props: Record<string, unknown>) => void;
  focusedUnitId?: string | null;
  placingObservation?: boolean;
  pendingMarkerLngLat?: [number, number] | null;
  onMapPlacementClick?: (lat: number, lon: number) => void;
  observationGeoJSON?: GeoJSONFeatureCollection | null;
  onObsClick?: (id: string, props: Record<string, unknown>) => void;
}

export default function MapView({
  indicatorGeoJSON,
  selectedCode,
  catalogGeoJSONs,
  visibleCatalogIds,
  onHuertoClick,
  focusedUnitId,
  placingObservation = false,
  pendingMarkerLngLat = null,
  onMapPlacementClick,
  observationGeoJSON = null,
  onObsClick,
}: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const [styleReady, setStyleReady] = useState(false);
  // Keep callbacks current without re-registering listeners
  const onHuertoClickRef = useRef(onHuertoClick);
  useEffect(() => { onHuertoClickRef.current = onHuertoClick; }, [onHuertoClick]);
  const onMapPlacementClickRef = useRef(onMapPlacementClick);
  useEffect(() => { onMapPlacementClickRef.current = onMapPlacementClick; }, [onMapPlacementClick]);
  const onObsClickRef = useRef(onObsClick);
  useEffect(() => { onObsClickRef.current = onObsClick; }, [onObsClick]);
  const pendingMarkerRef = useRef<maplibregl.Marker | null>(null);

  // ── Initialise map (once) ─────────────────────────────────────────────────
  useEffect(() => {
    if (!containerRef.current) return;

    const map = new maplibregl.Map({
      container: containerRef.current,
      style: BASEMAP_STYLE,
      center: PALMERAL_CENTER,
      zoom: PALMERAL_ZOOM,
    });

    map.addControl(new maplibregl.NavigationControl(), 'top-right');
    map.addControl(
      new maplibregl.ScaleControl({ maxWidth: 120, unit: 'metric' }),
      'bottom-right'
    );
    // attributionControl is enabled by default in MapLibre v4; no option needed.

    map.on('load', () => setStyleReady(true));

    // Click handler — stays registered for the lifetime of the map instance
    map.on('click', INDICATOR_FILL, (e) => {
      const feature = e.features?.[0];
      if (!feature) return;
      const props = (feature.properties ?? {}) as Record<string, unknown>;
      const unitId = props['unit_id'];
      if (typeof unitId === 'string') {
        onHuertoClickRef.current?.(unitId, props);
      }
    });

    // Pointer cursor on hover
    map.on('mouseenter', INDICATOR_FILL, () => {
      map.getCanvas().style.cursor = 'pointer';
    });
    map.on('mouseleave', INDICATOR_FILL, () => {
      map.getCanvas().style.cursor = '';
    });

    mapRef.current = map;
    return () => {
      map.remove();
      mapRef.current = null;
      setStyleReady(false);
    };
  }, []);

  // ── Update indicator layer when GeoJSON or code changes ───────────────────
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !styleReady) return;

    // Remove previous indicator layers
    for (const id of [INDICATOR_FILL, INDICATOR_OUTLINE]) {
      if (map.getLayer(id)) map.removeLayer(id);
    }
    if (map.getSource(INDICATOR_SOURCE)) map.removeSource(INDICATOR_SOURCE);

    if (!indicatorGeoJSON || indicatorGeoJSON.features.length === 0) return;

    map.addSource(INDICATOR_SOURCE, {
      type: 'geojson',
      // Cast through unknown: our loose GeoJSONFeatureCollection type is
      // structurally compatible at runtime; MapLibre validates the data itself.
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      data: indicatorGeoJSON as unknown as any,
    });

    // Fill: coloured by value_normalized with direction-aware ramp
    map.addLayer({
      id: INDICATOR_FILL,
      type: 'fill',
      source: INDICATOR_SOURCE,
      paint: {
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        'fill-color': buildFillColorExpression(selectedCode) as any,
        'fill-opacity': 0.78,
      },
    });

    // Outline
    map.addLayer({
      id: INDICATOR_OUTLINE,
      type: 'line',
      source: INDICATOR_SOURCE,
      paint: {
        'line-color': '#1a3d2b',
        'line-width': 0.6,
        'line-opacity': 0.7,
      },
    });
  }, [indicatorGeoJSON, selectedCode, styleReady]);

  // ── Sync catalogue layers ─────────────────────────────────────────────────
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !styleReady) return;

    // Layers that should be visible
    const wantedIds = new Set(
      visibleCatalogIds.filter((id) => id in catalogGeoJSONs)
    );

    // Remove layers that are no longer wanted
    for (const id of Object.keys(catalogGeoJSONs)) {
      const fillId = CATALOG_FILL_PREFIX + id;
      const outlineId = CATALOG_OUTLINE_PREFIX + id;
      const sourceId = CATALOG_SOURCE_PREFIX + id;
      if (!wantedIds.has(id)) {
        if (map.getLayer(fillId)) map.removeLayer(fillId);
        if (map.getLayer(outlineId)) map.removeLayer(outlineId);
        if (map.getSource(sourceId)) map.removeSource(sourceId);
      }
    }

    // Add layers that are newly wanted
    for (const id of wantedIds) {
      const sourceId = CATALOG_SOURCE_PREFIX + id;
      const fillId = CATALOG_FILL_PREFIX + id;
      const outlineId = CATALOG_OUTLINE_PREFIX + id;

      if (!map.getSource(sourceId)) {
        map.addSource(sourceId, {
          type: 'geojson',
          // eslint-disable-next-line @typescript-eslint/no-explicit-any
          data: catalogGeoJSONs[id] as unknown as any,
        });
      }
      if (!map.getLayer(fillId)) {
        map.addLayer({
          id: fillId,
          type: 'fill',
          source: sourceId,
          paint: { 'fill-color': CATALOG_FILL_COLOR },
        });
      }
      if (!map.getLayer(outlineId)) {
        map.addLayer({
          id: outlineId,
          type: 'line',
          source: sourceId,
          paint: { 'line-color': CATALOG_OUTLINE_COLOR, 'line-width': 1 },
        });
      }
    }
  }, [catalogGeoJSONs, visibleCatalogIds, styleReady]);

  // ── Fly to focused unit ───────────────────────────────────────────────────
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !focusedUnitId || !indicatorGeoJSON) return;

    const feature = indicatorGeoJSON.features.find(
      (f) => (f.properties as Record<string, unknown>)['unit_id'] === focusedUnitId
    );
    if (!feature?.geometry) return;

    // Extract all coordinate pairs from any GeoJSON geometry type
    const geom = feature.geometry as { type: string; coordinates: unknown };
    let coords: number[][] = [];
    if (geom.type === 'Polygon') {
      coords = (geom.coordinates as number[][][])[0];
    } else if (geom.type === 'MultiPolygon') {
      coords = (geom.coordinates as number[][][][]).flat(2);
    } else if (geom.type === 'Point') {
      coords = [geom.coordinates as number[]];
    }
    if (coords.length === 0) return;

    const lons = coords.map((c) => c[0]);
    const lats = coords.map((c) => c[1]);
    const sw: [number, number] = [Math.min(...lons), Math.min(...lats)];
    const ne: [number, number] = [Math.max(...lons), Math.max(...lats)];

    map.fitBounds([sw, ne], { padding: 80, maxZoom: 18, duration: 600 });
  }, [focusedUnitId, indicatorGeoJSON]);

  // ── Placement mode cursor + click ─────────────────────────────────────────
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    if (!placingObservation) {
      map.getCanvas().style.cursor = '';
      return;
    }
    map.getCanvas().style.cursor = 'crosshair';
    const handler = (e: maplibregl.MapMouseEvent) => {
      onMapPlacementClickRef.current?.(e.lngLat.lat, e.lngLat.lng);
    };
    map.on('click', handler);
    return () => {
      map.getCanvas().style.cursor = '';
      map.off('click', handler);
    };
  }, [placingObservation]);

  // ── Pending placement marker ──────────────────────────────────────────────
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    if (pendingMarkerLngLat) {
      const [lng, lat] = pendingMarkerLngLat;
      if (pendingMarkerRef.current) {
        pendingMarkerRef.current.setLngLat([lng, lat]);
      } else {
        const el = document.createElement('div');
        el.className = 'mapview-pending-marker';
        pendingMarkerRef.current = new maplibregl.Marker({ element: el })
          .setLngLat([lng, lat])
          .addTo(map);
      }
    } else {
      pendingMarkerRef.current?.remove();
      pendingMarkerRef.current = null;
    }
  }, [pendingMarkerLngLat]);

  // ── Observation GeoJSON layer ─────────────────────────────────────────────
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !styleReady) return;

    if (map.getLayer(OBS_CIRCLES)) map.removeLayer(OBS_CIRCLES);
    if (map.getSource(OBS_SOURCE)) map.removeSource(OBS_SOURCE);

    if (!observationGeoJSON || observationGeoJSON.features.length === 0) return;

    map.addSource(OBS_SOURCE, {
      type: 'geojson',
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      data: observationGeoJSON as unknown as any,
    });
    map.addLayer({
      id: OBS_CIRCLES,
      type: 'circle',
      source: OBS_SOURCE,
      paint: {
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        'circle-color': OBS_CATEGORY_MATCH_EXPR as any,
        'circle-radius': 7,
        'circle-stroke-width': 2,
        'circle-stroke-color': '#ffffff',
        'circle-opacity': 0.9,
      },
    });

    const clickHandler = (e: maplibregl.MapLayerMouseEvent) => {
      const feature = e.features?.[0];
      if (!feature) return;
      const props = (feature.properties ?? {}) as Record<string, unknown>;
      const id = props['id'];
      if (typeof id === 'string') onObsClickRef.current?.(id, props);
    };
    map.on('click', OBS_CIRCLES, clickHandler);
    map.on('mouseenter', OBS_CIRCLES, () => {
      map.getCanvas().style.cursor = 'pointer';
    });
    map.on('mouseleave', OBS_CIRCLES, () => {
      map.getCanvas().style.cursor = '';
    });

    return () => {
      map.off('click', OBS_CIRCLES, clickHandler);
    };
  }, [observationGeoJSON, styleReady]);

  return <div ref={containerRef} className="mapview" aria-label="Mapa interactivo del Palmeral de Elche" />;
}
