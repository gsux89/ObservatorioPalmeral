import { useId } from 'react';
import { formatPeriod } from '../utils';
import './TimeSlider.css';

interface Props {
  periods: string[];
  selectedPeriod: string | null;
  loading: boolean;
  onPeriodChange: (period: string) => void;
}

export default function TimeSlider({
  periods,
  selectedPeriod,
  loading,
  onPeriodChange,
}: Props) {
  const sliderId = useId();

  if (periods.length === 0) return null;

  const currentIndex = selectedPeriod ? periods.indexOf(selectedPeriod) : periods.length - 1;
  const safeIndex = currentIndex === -1 ? periods.length - 1 : currentIndex;

  return (
    <div className="time-slider">
      <div className="time-slider__labels">
        <span className="time-slider__edge">{formatPeriod(periods[0])}</span>
        <span className="time-slider__current">
          {selectedPeriod ? formatPeriod(selectedPeriod) : '—'}
          {loading && <span className="time-slider__dot" aria-label="Cargando" />}
        </span>
        <span className="time-slider__edge">{formatPeriod(periods[periods.length - 1])}</span>
      </div>
      <input
        id={sliderId}
        type="range"
        className="time-slider__input"
        min={0}
        max={periods.length - 1}
        value={safeIndex}
        onChange={(e) => onPeriodChange(periods[parseInt(e.target.value, 10)])}
        aria-label="Período temporal"
        aria-valuetext={selectedPeriod ?? undefined}
      />
    </div>
  );
}
