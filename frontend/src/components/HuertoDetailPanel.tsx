import { useEffect, useState, useCallback } from 'react';
import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  ReferenceLine,
} from 'recharts';
import { api } from '../api';
import type { IndicatorCode, TimeSeriesPoint, TimeSeriesResponse } from '../types';
import { INDICATOR_META, INDICATOR_CHART_COLOR } from '../colorRamp';
import { formatPeriod } from '../utils';
import ConfidenceBadge from './ConfidenceBadge';
import './HuertoDetailPanel.css';

const CODES: IndicatorCode[] = ['IEP', 'IVP', 'IEH', 'IET'];

interface Props {
  unitId: string;
  unitName: string | null;
  selectedPeriod: string | null;
  onClose: () => void;
}

// Custom dot: grey if unreliable
function CustomDot(props: {
  cx?: number;
  cy?: number;
  payload?: TimeSeriesPoint;
  color: string;
}) {
  const { cx, cy, payload, color } = props;
  if (cx == null || cy == null) return null;
  const fill = payload?.is_reliable === false ? '#9ca3af' : color;
  return <circle cx={cx} cy={cy} r={3} fill={fill} stroke="none" />;
}

// Custom tooltip
function CustomTooltip({
  active,
  payload,
}: {
  active?: boolean;
  payload?: Array<{ payload: TimeSeriesPoint; value: number | null }>;
}) {
  if (!active || !payload?.length) return null;
  const pt = payload[0].payload;
  return (
    <div className="hdp-tooltip">
      <p className="hdp-tooltip__period">{formatPeriod(pt.period)}</p>
      {pt.value_normalized != null && (
        <p>Normalizado: <strong>{pt.value_normalized.toFixed(3)}</strong></p>
      )}
      {pt.uncertainty != null && (
        <p>Incertidumbre: {(pt.uncertainty * 100).toFixed(0)}%</p>
      )}
      {pt.is_reliable === false && (
        <p className="hdp-tooltip__warn">Baja fiabilidad</p>
      )}
    </div>
  );
}

function buildCsv(
  unitId: string,
  seriesMap: Partial<Record<IndicatorCode, TimeSeriesResponse>>
): string {
  const header = 'unit_id,indicator_code,period,value,value_normalized,uncertainty,is_reliable';
  const rows: string[] = [header];
  for (const code of CODES) {
    const series = seriesMap[code];
    if (!series) continue;
    for (const pt of series.points) {
      rows.push(
        [
          unitId,
          code,
          pt.period,
          pt.value ?? '',
          pt.value_normalized ?? '',
          pt.uncertainty ?? '',
          pt.is_reliable ?? '',
        ].join(',')
      );
    }
  }
  return rows.join('\n');
}

export default function HuertoDetailPanel({
  unitId,
  unitName,
  selectedPeriod,
  onClose,
}: Props) {
  const [seriesMap, setSeriesMap] = useState<
    Partial<Record<IndicatorCode, TimeSeriesResponse>>
  >({});
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    setSeriesMap({});

    let cancelled = false;

    Promise.allSettled(
      CODES.map((code) =>
        api.timeseries(unitId, code).then((res) => ({ code, res }))
      )
    ).then((results) => {
      if (cancelled) return;
      const map: Partial<Record<IndicatorCode, TimeSeriesResponse>> = {};
      for (const r of results) {
        if (r.status === 'fulfilled') {
          map[r.value.code] = r.value.res;
        }
      }
      setSeriesMap(map);
      setLoading(false);
    });

    return () => {
      cancelled = true;
    };
  }, [unitId]);

  const handleDownload = useCallback(() => {
    const csv = buildCsv(unitId, seriesMap);
    const blob = new Blob([csv], { type: 'text/csv' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `palmeral_${unitId}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }, [unitId, seriesMap]);

  const displayName = unitName ?? unitId;

  return (
    <div className="hdp">
      <div className="hdp__header">
        <div>
          <p className="hdp__title">{displayName}</p>
          <p className="hdp__subtitle">{unitId}</p>
        </div>
        <button className="hdp__close" onClick={onClose} aria-label="Cerrar panel">
          ✕
        </button>
      </div>

      {loading ? (
        <div className="hdp__loading">Cargando series temporales…</div>
      ) : (
        <div className="hdp__body">
          {CODES.map((code) => {
            const series = seriesMap[code];
            const meta = INDICATOR_META[code];
            const color = INDICATOR_CHART_COLOR[code];
            const points = series?.points ?? [];

            // Find current period value for badge
            const curPt = selectedPeriod
              ? points.find((p) => p.period === selectedPeriod)
              : null;

            return (
              <div key={code} className="hdp__chart-section">
                <div className="hdp__chart-header">
                  <span className="hdp__chart-code" style={{ color }}>
                    {code}
                  </span>
                  <span className="hdp__chart-label">{meta.label.replace(` (${code})`, '')}</span>
                  {curPt != null && (
                    <ConfidenceBadge uncertainty={curPt.uncertainty} />
                  )}
                  {curPt?.value_normalized != null && (
                    <span className="hdp__chart-curval">
                      {curPt.value_normalized.toFixed(2)}
                    </span>
                  )}
                </div>

                {points.length === 0 ? (
                  <p className="hdp__no-data">Sin datos</p>
                ) : (
                  <ResponsiveContainer width="100%" height={90}>
                    <LineChart data={points} margin={{ top: 4, right: 4, left: -28, bottom: 0 }}>
                      <XAxis
                        dataKey="period"
                        tickFormatter={formatPeriod}
                        tick={{ fontSize: 9 }}
                        tickLine={false}
                        interval="preserveStartEnd"
                      />
                      <YAxis
                        domain={[0, 1]}
                        tick={{ fontSize: 9 }}
                        tickLine={false}
                        axisLine={false}
                        tickCount={3}
                      />
                      <Tooltip content={<CustomTooltip />} />
                      {selectedPeriod && (
                        <ReferenceLine
                          x={selectedPeriod}
                          stroke={color}
                          strokeDasharray="3 3"
                          strokeOpacity={0.6}
                        />
                      )}
                      <Line
                        type="monotone"
                        dataKey="value_normalized"
                        stroke={color}
                        strokeWidth={1.5}
                        dot={<CustomDot color={color} />}
                        activeDot={{ r: 4 }}
                        connectNulls={false}
                        isAnimationActive={false}
                      />
                    </LineChart>
                  </ResponsiveContainer>
                )}
              </div>
            );
          })}
        </div>
      )}

      <div className="hdp__footer">
        <button
          className="hdp__download-btn"
          onClick={handleDownload}
          disabled={loading}
        >
          ↓ Descargar CSV
        </button>
      </div>
    </div>
  );
}
