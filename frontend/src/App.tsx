import { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import { api, isLayerDetailVector } from './api';
import type { GeoJSONFeatureCollection } from './api';
import type { AoiStat, IndicatorCode, IndicatorRecord, LayerSummary } from './types';
import { avg } from './utils';
import Landing from './pages/Landing';
import MethodologyPage from './pages/MethodologyPage';
import MapView from './components/MapView';
import LayerSelector from './components/LayerSelector';
import Legend from './components/Legend';
import IndicatorCards from './components/IndicatorCards';
import TimeSlider from './components/TimeSlider';
import HuertoDetailPanel from './components/HuertoDetailPanel';
import AlertPanel from './components/AlertPanel';
import DownloadsSection from './components/DownloadsSection';
import ObservationForm from './components/ObservationForm';
import './App.css';

const CODES: IndicatorCode[] = ['IEP', 'IVP', 'IEH', 'IET'];

type View = 'landing' | 'map' | 'methodology';

interface ClickedHuerto {
  unitId: string;
  name: string | null;
}

export default function App() {
  const [view, setView] = useState<View>('landing');
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const sidebarRef = useRef<HTMLElement>(null);

  // ── Remote data ────────────────────────────────────────────────────────────
  const [layers, setLayers] = useState<LayerSummary[]>([]);
  const [indicatorsIndex, setIndicatorsIndex] = useState<
    Partial<Record<IndicatorCode, string[]>>
  >({});

  // ── Indicator selection ───────────────────────────────────────────────────
  const [selectedCode, setSelectedCode] = useState<IndicatorCode>('IEP');
  const [selectedPeriod, setSelectedPeriod] = useState<string | null>(null);
  const [indicatorGeoJSON, setIndicatorGeoJSON] =
    useState<GeoJSONFeatureCollection | null>(null);
  const [geoJSONLoading, setGeoJSONLoading] = useState(false);
  const [geoJSONError, setGeoJSONError] = useState<string | null>(null);

  // ── AOI stats records ─────────────────────────────────────────────────────
  const [allRecords, setAllRecords] = useState<IndicatorRecord[]>([]);
  const [prevRecords, setPrevRecords] = useState<IndicatorRecord[]>([]);

  // ── Catalogue layer toggles ───────────────────────────────────────────────
  const [toggledCatalogIds, setToggledCatalogIds] = useState<string[]>([]);
  const [catalogGeoJSONs, setCatalogGeoJSONs] = useState<
    Record<string, GeoJSONFeatureCollection>
  >({});

  // ── Clicked/focused huerto ────────────────────────────────────────────────
  const [clickedHuerto, setClickedHuerto] = useState<ClickedHuerto | null>(null);
  const [focusedUnitId, setFocusedUnitId] = useState<string | null>(null);

  // ── Citizen-science observation state ─────────────────────────────────────
  const [placingObservation, setPlacingObservation] = useState(false);
  const [pendingLatLon, setPendingLatLon] = useState<[number, number] | null>(null);
  const [showObsForm, setShowObsForm] = useState(false);
  const [obsLayerGeoJSON, setObsLayerGeoJSON] = useState<GeoJSONFeatureCollection | null>(null);

  // ── Fetch observation layer on first map view ────────────────────────────
  useEffect(() => {
    if (view !== 'map') return;
    api.observationLayer().then(setObsLayerGeoJSON).catch(() => {/* no obs yet */});
  }, [view]);

  // ── Fetch layers + health on first map view ───────────────────────────────
  useEffect(() => {
    if (view !== 'map') return;

    void Promise.all([api.layers(true), api.health()]).then(
      ([layersData, healthData]) => {
        setLayers(layersData);
        setIndicatorsIndex(healthData.indicators_index);
        const periods = healthData.indicators_index['IEP'] ?? [];
        if (periods.length > 0) {
          setSelectedPeriod(periods[periods.length - 1]);
        }
      }
    );
  }, [view]);

  // ── Auto-update selected period when indicator code changes ───────────────
  useEffect(() => {
    const periods = indicatorsIndex[selectedCode] ?? [];
    setSelectedPeriod(periods.length > 0 ? periods[periods.length - 1] : null);
  }, [selectedCode, indicatorsIndex]);

  // ── Fetch indicator GeoJSON when code or period changes ───────────────────
  useEffect(() => {
    if (!selectedPeriod) {
      setIndicatorGeoJSON(null);
      return;
    }

    let cancelled = false;
    setGeoJSONLoading(true);
    setGeoJSONError(null);

    api
      .indicatorLayer(selectedCode, selectedPeriod)
      .then((detail) => {
        if (!cancelled) setIndicatorGeoJSON(detail.geojson);
      })
      .catch((err: unknown) => {
        if (!cancelled)
          setGeoJSONError(err instanceof Error ? err.message : String(err));
      })
      .finally(() => {
        if (!cancelled) setGeoJSONLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [selectedCode, selectedPeriod]);

  // ── Fetch AOI records for current + previous period ───────────────────────
  useEffect(() => {
    if (!selectedPeriod) {
      setAllRecords([]);
      setPrevRecords([]);
      return;
    }

    let cancelled = false;

    Promise.allSettled(
      CODES.map((code) => api.indicatorRecords(code, selectedPeriod))
    ).then((results) => {
      if (cancelled) return;
      const records: IndicatorRecord[] = [];
      for (const r of results) {
        if (r.status === 'fulfilled') records.push(...r.value.items);
      }
      setAllRecords(records);
    });

    const periods = indicatorsIndex[selectedCode] ?? [];
    const idx = periods.indexOf(selectedPeriod);
    const prevPeriod = idx > 0 ? periods[idx - 1] : null;

    if (prevPeriod) {
      Promise.allSettled(
        CODES.map((code) => api.indicatorRecords(code, prevPeriod))
      ).then((results) => {
        if (cancelled) return;
        const records: IndicatorRecord[] = [];
        for (const r of results) {
          if (r.status === 'fulfilled') records.push(...r.value.items);
        }
        setPrevRecords(records);
      });
    } else {
      setPrevRecords([]);
    }

    return () => {
      cancelled = true;
    };
  }, [selectedPeriod, selectedCode, indicatorsIndex]);

  // ── AOI stats ─────────────────────────────────────────────────────────────
  const aoiStats = useMemo((): Partial<Record<IndicatorCode, AoiStat>> => {
    const result: Partial<Record<IndicatorCode, AoiStat>> = {};
    for (const code of CODES) {
      const cur = allRecords.filter((r) => r.indicator_code === code);
      const prev = prevRecords.filter((r) => r.indicator_code === code);
      const curVals = cur.flatMap((r) =>
        r.value_normalized != null ? [r.value_normalized] : []
      );
      const prevVals = prev.flatMap((r) =>
        r.value_normalized != null ? [r.value_normalized] : []
      );
      const curU = cur.flatMap((r) => (r.uncertainty != null ? [r.uncertainty] : []));
      const mean = curVals.length > 0 ? avg(curVals) : null;
      const prevMean = prevVals.length > 0 ? avg(prevVals) : null;
      result[code] = {
        mean,
        uncertainty: curU.length > 0 ? avg(curU) : null,
        trend: mean != null && prevMean != null ? mean - prevMean : null,
      };
    }
    return result;
  }, [allRecords, prevRecords]);

  // ── Toggle catalogue layer ────────────────────────────────────────────────
  const handleToggleLayer = useCallback(
    (id: string) => {
      setToggledCatalogIds((prev) => {
        if (prev.includes(id)) {
          return prev.filter((l) => l !== id);
        }
        if (!catalogGeoJSONs[id]) {
          void api.catalogLayer(id).then((detail) => {
            if (isLayerDetailVector(detail)) {
              setCatalogGeoJSONs((c) => ({ ...c, [id]: detail.geojson }));
            }
          });
        }
        return [...prev, id];
      });
    },
    [catalogGeoJSONs]
  );

  // ── Huerto click (from map) ───────────────────────────────────────────────
  const handleHuertoClick = useCallback(
    (unitId: string, props: Record<string, unknown>) => {
      if (placingObservation) return;
      const name =
        typeof props['name'] === 'string'
          ? props['name']
          : typeof props['nombre'] === 'string'
          ? props['nombre']
          : null;
      setClickedHuerto({ unitId, name });
      setFocusedUnitId(unitId);
      setSidebarOpen(false);
    },
    [placingObservation]
  );

  // ── Map placement click (citizen observation) ────────────────────────────
  const handleMapPlacementClick = useCallback((lat: number, lon: number) => {
    setPendingLatLon([lat, lon]);
    setPlacingObservation(false);
    setShowObsForm(true);
    setClickedHuerto(null);
  }, []);

  const handleObsCreated = useCallback(() => {
    api.observationLayer().then(setObsLayerGeoJSON).catch(() => {});
  }, []);

  const handleObsFormClose = useCallback(() => {
    setShowObsForm(false);
    setPendingLatLon(null);
    setPlacingObservation(false);
  }, []);

  const handleFabClick = useCallback(() => {
    if (placingObservation) {
      setPlacingObservation(false);
      setPendingLatLon(null);
    } else {
      setPlacingObservation(true);
      setShowObsForm(false);
      setClickedHuerto(null);
    }
  }, [placingObservation]);

  // ── Alert click (from sidebar, flies to unit) ────────────────────────────
  const handleAlertClick = useCallback((unitId: string) => {
    setClickedHuerto({ unitId, name: null });
    setFocusedUnitId(unitId);
    setSidebarOpen(false);
  }, []);

  // ── Mobile sidebar close on outside click ─────────────────────────────────
  useEffect(() => {
    if (!sidebarOpen) return;
    const handler = (e: MouseEvent) => {
      if (sidebarRef.current && !sidebarRef.current.contains(e.target as Node)) {
        setSidebarOpen(false);
      }
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, [sidebarOpen]);

  // ── Routing ───────────────────────────────────────────────────────────────
  if (view === 'landing') {
    return (
      <Landing
        onEnter={() => setView('map')}
        onMethodology={() => setView('methodology')}
      />
    );
  }

  if (view === 'methodology') {
    return <MethodologyPage onBack={() => setView(view === 'methodology' ? 'map' : 'landing')} />;
  }

  const periods = indicatorsIndex[selectedCode] ?? [];

  const statusMessage = geoJSONLoading
    ? 'Cargando datos…'
    : geoJSONError
    ? `Sin datos: ${geoJSONError}`
    : indicatorGeoJSON === null && selectedPeriod
    ? 'Sin datos para este período'
    : null;

  const statusClass = geoJSONLoading
    ? 'app-geojson-status--loading'
    : geoJSONError
    ? 'app-geojson-status--error'
    : 'app-geojson-status--empty';

  return (
    <>
      {/* Skip navigation link for keyboard users */}
      <a href="#main-map" className="skip-nav">
        Saltar al mapa
      </a>

      <div className="app-map-page">
        {/* ── Mobile sidebar toggle ── */}
        <button
          className={`app-sidebar-toggle ${sidebarOpen ? 'app-sidebar-toggle--open' : ''}`}
          onClick={() => setSidebarOpen((v) => !v)}
          aria-expanded={sidebarOpen}
          aria-controls="app-sidebar"
          aria-label={sidebarOpen ? 'Cerrar panel de control' : 'Abrir panel de control'}
        >
          <span aria-hidden="true">{sidebarOpen ? '✕' : '☰'}</span>
        </button>

        {/* ── Mobile overlay backdrop ── */}
        {sidebarOpen && (
          <div
            className="app-sidebar-backdrop"
            aria-hidden="true"
            onClick={() => setSidebarOpen(false)}
          />
        )}

        {/* ── Sidebar ── */}
        <aside
          id="app-sidebar"
          ref={sidebarRef}
          className={`app-sidebar ${sidebarOpen ? 'app-sidebar--open' : ''}`}
          aria-label="Panel de control"
        >
          <div className="app-sidebar__header">
            <span className="app-sidebar__title">
              Observatorio<br />del Palmeral
            </span>
            <div className="app-sidebar__header-actions">
              <button
                className="app-methodology-btn"
                onClick={() => setView('methodology')}
                aria-label="Ver metodología y limitaciones"
              >
                Metodología
              </button>
              <button className="app-back-btn" onClick={() => setView('landing')}>
                ← Inicio
              </button>
            </div>
          </div>

          <div className="app-sidebar__scroll">
            <IndicatorCards aoiStats={aoiStats} selectedPeriod={selectedPeriod} />

            <AlertPanel
              selectedPeriod={selectedPeriod}
              onAlertClick={handleAlertClick}
            />

            <LayerSelector
              layers={layers}
              indicatorsIndex={indicatorsIndex}
              selectedCode={selectedCode}
              toggledCatalogIds={toggledCatalogIds}
              onCodeChange={setSelectedCode}
              onToggleLayer={handleToggleLayer}
            />

            <Legend selectedCode={selectedCode} />

            <DownloadsSection
              selectedCode={selectedCode}
              selectedPeriod={selectedPeriod}
              indicatorGeoJSON={indicatorGeoJSON}
            />
          </div>
        </aside>

        {/* ── Map column ── */}
        <div className="app-map-column">
          <div id="main-map" className="app-map-area" tabIndex={-1}>
            <MapView
              indicatorGeoJSON={indicatorGeoJSON}
              selectedCode={selectedCode}
              catalogGeoJSONs={catalogGeoJSONs}
              visibleCatalogIds={toggledCatalogIds}
              onHuertoClick={handleHuertoClick}
              focusedUnitId={focusedUnitId}
              placingObservation={placingObservation}
              pendingMarkerLngLat={pendingLatLon ? [pendingLatLon[1], pendingLatLon[0]] : null}
              onMapPlacementClick={handleMapPlacementClick}
              observationGeoJSON={obsLayerGeoJSON}
            />

            {statusMessage && (
              <div
                className={`app-geojson-status ${statusClass}`}
                role="status"
                aria-live="polite"
              >
                {statusMessage}
              </div>
            )}

            {clickedHuerto && !showObsForm && (
              <HuertoDetailPanel
                unitId={clickedHuerto.unitId}
                unitName={clickedHuerto.name}
                selectedPeriod={selectedPeriod}
                onClose={() => {
                  setClickedHuerto(null);
                  setFocusedUnitId(null);
                }}
              />
            )}

            {showObsForm && pendingLatLon && (
              <ObservationForm
                latLon={pendingLatLon}
                onClose={handleObsFormClose}
                onObsCreated={handleObsCreated}
              />
            )}

            {placingObservation && (
              <div className="app-placement-banner" role="status" aria-live="polite">
                Haz clic en el mapa para situar tu observación
              </div>
            )}

            <button
              className={`app-obs-fab${placingObservation ? ' app-obs-fab--cancel' : ''}`}
              onClick={handleFabClick}
              aria-label={placingObservation ? 'Cancelar observación' : 'Añadir observación ciudadana'}
            >
              {placingObservation ? '✕ Cancelar' : '📍 Añadir observación'}
            </button>
          </div>

          <TimeSlider
            periods={periods}
            selectedPeriod={selectedPeriod}
            loading={geoJSONLoading}
            onPeriodChange={setSelectedPeriod}
          />
        </div>
      </div>
    </>
  );
}
