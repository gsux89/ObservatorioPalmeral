import type { IndicatorCode } from './types';

/**
 * Five-stop sequential color ramp from critical (red) to excellent (green).
 * Shared between MapView (MapLibre paint expression) and Legend (CSS gradient).
 *
 * The ramp represents HEALTH direction: higher value → greener.
 * For stress indicators (IEH, IET) the color is applied to (1 - value_normalized)
 * so that red still means "bad" regardless of indicator direction.
 */
export const COLOR_STOPS = [
  { at: 0.00, hex: '#d73027', label: 'Crítico' },
  { at: 0.25, hex: '#f46d43', label: 'Preocupante' },
  { at: 0.50, hex: '#fee090', label: 'Vigilancia' },
  { at: 0.75, hex: '#a6d96a', label: 'Bueno' },
  { at: 1.00, hex: '#1a9641', label: 'Excelente' },
] as const;

export type ColorStop = (typeof COLOR_STOPS)[number];

/** Metadata for each indicator code used by Legend and MapView. */
export const INDICATOR_META: Record<
  IndicatorCode,
  { label: string; higherIsBetter: boolean; direction: string }
> = {
  IEP: {
    label: 'Estado del Palmeral (IEP)',
    higherIsBetter: true,
    direction: 'Mayor valor → mejor estado',
  },
  IVP: {
    label: 'Vitalidad (IVP)',
    higherIsBetter: true,
    direction: 'Mayor valor → mayor vitalidad',
  },
  IEH: {
    label: 'Estrés Hídrico (IEH)',
    higherIsBetter: false,
    direction: 'Mayor valor → mayor estrés hídrico',
  },
  IET: {
    label: 'Estrés Térmico (IET)',
    higherIsBetter: false,
    direction: 'Mayor valor → mayor anomalía térmica',
  },
};

/** Chart line color per indicator, distinct from the choropleth ramp. */
export const INDICATOR_CHART_COLOR: Record<IndicatorCode, string> = {
  IEP: '#16a34a',
  IVP: '#0d9488',
  IEH: '#2563eb',
  IET: '#dc2626',
};

/**
 * Build the MapLibre GL JS data-driven fill-color expression for the
 * indicator layer.
 *
 * For stress indicators (IEH, IET), value_normalized is inverted before the
 * ramp so that red always means "bad" and green always means "good".
 *
 * Returns a value typed as `unknown` — cast to the MapLibre paint property
 * type at the call site.
 */
export function buildFillColorExpression(code: IndicatorCode): unknown {
  const inv = !INDICATOR_META[code].higherIsBetter;

  // value expression: inverted for stress indicators
  const valExpr = inv
    ? ['-', 1, ['coalesce', ['to-number', ['get', 'value_normalized'], 0], 0]]
    : ['coalesce', ['to-number', ['get', 'value_normalized'], 0], 0];

  return [
    'case',
    // null / missing → neutral gray
    ['!', ['has', 'value_normalized']],
    '#9ca3af',
    [
      'interpolate',
      ['linear'],
      valExpr,
      ...COLOR_STOPS.flatMap(({ at, hex }) => [at, hex]),
    ],
  ];
}
