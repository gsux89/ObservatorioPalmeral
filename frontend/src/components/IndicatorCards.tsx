import type { IndicatorCode, AoiStat } from '../types';
import { INDICATOR_META, INDICATOR_CHART_COLOR } from '../colorRamp';
import { formatPeriodFull } from '../utils';
import ConfidenceBadge from './ConfidenceBadge';
import './IndicatorCards.css';

const CODES: IndicatorCode[] = ['IEP', 'IVP', 'IEH', 'IET'];

interface Props {
  aoiStats: Partial<Record<IndicatorCode, AoiStat>>;
  selectedPeriod: string | null;
}

function TrendArrow({ trend, higherIsBetter }: { trend: number | null; higherIsBetter: boolean }) {
  if (trend === null) return <span className="ic-trend ic-trend--neutral">→</span>;
  const improved = higherIsBetter ? trend > 0 : trend < 0;
  const neutral = Math.abs(trend) < 0.005;
  if (neutral) return <span className="ic-trend ic-trend--neutral">→</span>;
  return (
    <span className={`ic-trend ${improved ? 'ic-trend--up' : 'ic-trend--down'}`}>
      {improved ? '↑' : '↓'}
    </span>
  );
}

export default function IndicatorCards({ aoiStats, selectedPeriod }: Props) {
  return (
    <div className="indicator-cards">
      <h3 className="ic-section-title">
        Resumen AOI{selectedPeriod ? ` · ${formatPeriodFull(selectedPeriod)}` : ''}
      </h3>
      <div className="ic-grid">
        {CODES.map((code) => {
          const stat = aoiStats[code];
          const meta = INDICATOR_META[code];
          const color = INDICATOR_CHART_COLOR[code];
          const val = stat?.mean ?? null;
          const barPct = val !== null ? Math.round(val * 100) : 0;

          return (
            <div key={code} className="ic-card">
              <div className="ic-card__top">
                <span className="ic-card__code" style={{ color }}>
                  {code}
                </span>
                <TrendArrow trend={stat?.trend ?? null} higherIsBetter={meta.higherIsBetter} />
              </div>
              <div className="ic-card__value">
                {val !== null ? val.toFixed(2) : '–'}
              </div>
              <div className="ic-card__bar-track">
                <div
                  className="ic-card__bar-fill"
                  style={{ width: `${barPct}%`, background: color }}
                />
              </div>
              <div className="ic-card__footer">
                <ConfidenceBadge uncertainty={stat?.uncertainty ?? null} />
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
