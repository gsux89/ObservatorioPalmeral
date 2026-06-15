import { useEffect, useState, useCallback } from 'react';
import { api } from '../api';
import type { AlertRecord } from '../types';
import { formatPeriodFull } from '../utils';
import ConfidenceBadge from './ConfidenceBadge';
import './AlertPanel.css';

const ALERT_LABEL: Record<string, string> = {
  VEGETATION_DECLINE: 'Declive de vitalidad',
  THERMAL_STRESS: 'Estrés térmico',
  MOISTURE_STRESS: 'Estrés hídrico',
  COMPOSITE_CRITICAL: 'Estado crítico',
};

const ALERT_COLOR: Record<string, string> = {
  VEGETATION_DECLINE: '#16a34a',
  THERMAL_STRESS: '#dc2626',
  MOISTURE_STRESS: '#2563eb',
  COMPOSITE_CRITICAL: '#7c3aed',
};

function alertTypesToSpanish(types: string): string {
  return types
    .split('|')
    .map((t) => ALERT_LABEL[t.trim()] ?? t)
    .join(' · ');
}

interface Props {
  selectedPeriod: string | null;
  onAlertClick: (unitId: string) => void;
}

export default function AlertPanel({ selectedPeriod, onAlertClick }: Props) {
  const [alerts, setAlerts] = useState<AlertRecord[]>([]);
  const [availablePeriods, setAvailablePeriods] = useState<string[]>([]);
  const [alertPeriod, setAlertPeriod] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [expanded, setExpanded] = useState<string | null>(null);

  const fetchAlerts = useCallback((period: string | null) => {
    setLoading(true);
    api
      .alerts(period)
      .then((res) => {
        setAlerts(res.items);
        setAvailablePeriods(res.available_periods);
        setAlertPeriod(res.period);
      })
      .catch(() => {
        setAlerts([]);
      })
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    fetchAlerts(selectedPeriod);
  }, [selectedPeriod, fetchAlerts]);

  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent, unitId: string) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        onAlertClick(unitId);
      }
    },
    [onAlertClick]
  );

  if (!loading && alerts.length === 0 && availablePeriods.length === 0) {
    return null;
  }

  return (
    <section className="alert-panel" aria-labelledby="ap-title">
      <div className="ap-header">
        <h3 className="ap-title" id="ap-title">
          Zonas prioritarias
        </h3>
        {alertPeriod && (
          <span className="ap-period">{formatPeriodFull(alertPeriod)}</span>
        )}
      </div>

      {loading && <p className="ap-loading" aria-live="polite">Cargando alertas…</p>}

      {!loading && alerts.length === 0 && (
        <p className="ap-empty">Sin alertas para este período.</p>
      )}

      <ol className="ap-list" role="list" aria-label="Zonas de inspección prioritaria">
        {alerts.slice(0, 8).map((alert, i) => {
          const color = ALERT_COLOR[alert.alert_type] ?? '#6b7280';
          const isExpanded = expanded === alert.unit_id;

          return (
            <li
              key={`${alert.unit_id}-${i}`}
              className={`ap-item ${isExpanded ? 'ap-item--expanded' : ''}`}
              role="listitem"
            >
              <button
                className="ap-item__btn"
                onClick={() => {
                  onAlertClick(alert.unit_id);
                  setExpanded(isExpanded ? null : alert.unit_id);
                }}
                onKeyDown={(e) => handleKeyDown(e, alert.unit_id)}
                aria-expanded={isExpanded}
                aria-label={`Zona ${alert.unit_id}: ${alertTypesToSpanish(alert.alert_types)}. Prioridad ${alert.priority_score.toFixed(2)}.`}
              >
                <span className="ap-item__rank" aria-hidden="true">
                  {i + 1}
                </span>

                <div className="ap-item__main">
                  <div className="ap-item__top">
                    <span className="ap-item__uid">{alert.unit_id}</span>
                    <span className="ap-item__score">{alert.priority_score.toFixed(2)}</span>
                    {alert.needs_verification && (
                      <span className="ap-item__verify-badge" title="Requiere verificación de campo">
                        ⚠
                      </span>
                    )}
                  </div>

                  <div className="ap-item__types">
                    {alert.alert_types.split('|').map((t) => (
                      <span
                        key={t}
                        className="ap-item__type-tag"
                        style={{ background: `${ALERT_COLOR[t.trim()] ?? '#6b7280'}22`, color: ALERT_COLOR[t.trim()] ?? '#6b7280' }}
                      >
                        {ALERT_LABEL[t.trim()] ?? t}
                      </span>
                    ))}
                  </div>

                  <div className="ap-item__bar-track" aria-hidden="true">
                    <div
                      className="ap-item__bar-fill"
                      style={{ width: `${alert.priority_score * 100}%`, background: color }}
                    />
                  </div>
                </div>

                <ConfidenceBadge uncertainty={alert.uncertainty} />
              </button>

              {isExpanded && (
                <div className="ap-item__detail" role="region" aria-label={`Detalle de alerta ${alert.unit_id}`}>
                  <p className="ap-item__why">{alert.why}</p>
                  {Object.keys(alert.evidence).length > 0 && (
                    <dl className="ap-item__evidence">
                      {Object.entries(alert.evidence).map(([k, v]) => (
                        <div key={k} className="ap-item__ev-row">
                          <dt>{k.replace(/_/g, ' ')}</dt>
                          <dd>{typeof v === 'number' ? v.toFixed(3) : String(v)}</dd>
                        </div>
                      ))}
                    </dl>
                  )}
                </div>
              )}
            </li>
          );
        })}
      </ol>

      {alerts.length === 0 && !loading && availablePeriods.length > 0 && (
        <p className="ap-hint">
          Datos de alertas disponibles:{' '}
          {availablePeriods.slice(-3).map((p) => (
            <button
              key={p}
              className="ap-period-btn"
              onClick={() => fetchAlerts(p)}
            >
              {p}
            </button>
          ))}
        </p>
      )}

      {alerts.length > 0 && (
        <p className="ap-note">
          Prioridad = severidad × confianza. ⚠ = verificación de campo recomendada.
        </p>
      )}
    </section>
  );
}
