import { COLOR_STOPS, INDICATOR_META } from '../colorRamp';
import type { IndicatorCode } from '../types';
import './Legend.css';

interface Props {
  selectedCode: IndicatorCode;
}

export default function Legend({ selectedCode }: Props) {
  const meta = INDICATOR_META[selectedCode];

  // For stress indicators, low on the ramp = good, high = bad;
  // the gradient labels are swapped relative to the value axis.
  const stops = meta.higherIsBetter ? COLOR_STOPS : [...COLOR_STOPS].reverse();

  const gradientStops = COLOR_STOPS.map(
    ({ at, hex }) => `${hex} ${Math.round(at * 100)}%`
  ).join(', ');

  return (
    <div className="legend">
      <h3 className="legend__title">Leyenda</h3>

      <p className="legend__indicator">{meta.label}</p>
      <p className="legend__direction">{meta.direction}</p>

      {/* Color ramp bar */}
      <div className="legend__ramp-wrap">
        <span className="legend__ramp-label legend__ramp-label--low">
          {stops[0].label}
        </span>
        <div
          className="legend__ramp-bar"
          style={{
            background: `linear-gradient(to right, ${
              meta.higherIsBetter
                ? gradientStops
                : [...COLOR_STOPS]
                    .reverse()
                    .map(({ at, hex }) => `${hex} ${Math.round(at * 100)}%`)
                    .join(', ')
            })`,
          }}
          aria-label="Rampa de color del indicador"
        />
        <span className="legend__ramp-label legend__ramp-label--high">
          {stops[stops.length - 1].label}
        </span>
      </div>

      {/* Discrete swatches */}
      <ul className="legend__swatches">
        {stops.map(({ hex, label }) => (
          <li key={label} className="legend__swatch-item">
            <span
              className="legend__swatch"
              style={{ background: hex }}
              aria-hidden="true"
            />
            <span className="legend__swatch-label">{label}</span>
          </li>
        ))}
        <li className="legend__swatch-item">
          <span
            className="legend__swatch legend__swatch--nodata"
            aria-hidden="true"
          />
          <span className="legend__swatch-label">Sin datos</span>
        </li>
      </ul>

      <p className="legend__note">
        Basado en <code>value_normalized</code> [0–1]. Registros con
        incertidumbre &gt; 0,40 pueden no ser fiables.
      </p>
    </div>
  );
}
