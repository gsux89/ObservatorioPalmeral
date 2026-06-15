import './ConfidenceBadge.css';

interface Props {
  uncertainty: number | null;
}

interface Level {
  label: string;
  cls: string;
}

function getLevel(u: number | null): Level {
  if (u === null) return { label: '?', cls: 'cb--unknown' };
  if (u < 0.20) return { label: 'Alta', cls: 'cb--high' };
  if (u < 0.40) return { label: 'Fiable', cls: 'cb--ok' };
  if (u < 0.70) return { label: 'Verificar', cls: 'cb--warn' };
  return { label: 'No fiable', cls: 'cb--low' };
}

export default function ConfidenceBadge({ uncertainty }: Props) {
  const { label, cls } = getLevel(uncertainty);
  const title =
    uncertainty !== null
      ? `Incertidumbre: ${(uncertainty * 100).toFixed(0)}%`
      : 'Incertidumbre desconocida';
  return (
    <span className={`cb ${cls}`} title={title}>
      {label}
    </span>
  );
}
