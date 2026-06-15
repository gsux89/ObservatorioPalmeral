import type { IndicatorCode, LayerSummary } from '../types';
import './LayerSelector.css';

const CODES: IndicatorCode[] = ['IEP', 'IVP', 'IEH', 'IET'];

const CODE_LABELS: Record<IndicatorCode, string> = {
  IEP: 'Estado del Palmeral',
  IVP: 'Vitalidad',
  IEH: 'Estrés Hídrico',
  IET: 'Estrés Térmico',
};

interface Props {
  layers: LayerSummary[];
  indicatorsIndex: Partial<Record<IndicatorCode, string[]>>;
  selectedCode: IndicatorCode;
  toggledCatalogIds: string[];
  onCodeChange: (code: IndicatorCode) => void;
  onToggleLayer: (id: string) => void;
}

export default function LayerSelector({
  layers,
  indicatorsIndex,
  selectedCode,
  toggledCatalogIds,
  onCodeChange,
  onToggleLayer,
}: Props) {
  const catalogLayers = layers.filter(
    (l) =>
      l.available &&
      l.type === 'geojson' &&
      !l.id.startsWith('indicators-') &&
      l.indicator_codes.length === 0
  );

  return (
    <div className="layer-selector">

      {/* ── Indicator selector ── */}
      <section className="ls-section">
        <h3 className="ls-section__title">Indicador</h3>
        <div className="ls-code-grid">
          {CODES.map((code) => {
            const periods = indicatorsIndex[code] ?? [];
            const hasData = periods.length > 0;
            return (
              <button
                key={code}
                className={`ls-code-btn ${selectedCode === code ? 'ls-code-btn--active' : ''} ${!hasData ? 'ls-code-btn--disabled' : ''}`}
                onClick={() => hasData && onCodeChange(code)}
                title={hasData ? CODE_LABELS[code] : 'Sin datos disponibles'}
                disabled={!hasData}
              >
                <span className="ls-code-btn__code">{code}</span>
                <span className="ls-code-btn__label">{CODE_LABELS[code]}</span>
              </button>
            );
          })}
        </div>
      </section>

      {/* ── Catalogue layer toggles ── */}
      {catalogLayers.length > 0 && (
        <section className="ls-section">
          <h3 className="ls-section__title">Capas adicionales</h3>
          <ul className="ls-layer-list">
            {catalogLayers.map((layer) => {
              const isOn = toggledCatalogIds.includes(layer.id);
              return (
                <li key={layer.id} className="ls-layer-item">
                  <label className="ls-toggle">
                    <input
                      type="checkbox"
                      checked={isOn}
                      onChange={() => onToggleLayer(layer.id)}
                      className="ls-toggle__input"
                    />
                    <span className="ls-toggle__track" />
                    <span className="ls-layer-item__label">{layer.title}</span>
                  </label>
                  {layer.period_range && (
                    <span className="ls-layer-item__meta">
                      {layer.period_range.first} – {layer.period_range.last}
                    </span>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      )}
    </div>
  );
}
