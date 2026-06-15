const MONTH_NAMES = [
  'enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio',
  'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre',
];

/** '2024-05' → 'may. 2024' */
export function formatPeriod(period: string): string {
  const [year, month] = period.split('-');
  const idx = parseInt(month, 10) - 1;
  return `${MONTH_NAMES[idx]?.slice(0, 3) ?? month}. ${year}`;
}

/** '2024-05' → 'Mayo 2024' */
export function formatPeriodFull(period: string): string {
  const [year, month] = period.split('-');
  const idx = parseInt(month, 10) - 1;
  const name = MONTH_NAMES[idx] ?? month;
  return `${name.charAt(0).toUpperCase()}${name.slice(1)} ${year}`;
}

export function avg(arr: number[]): number {
  return arr.reduce((a, b) => a + b, 0) / arr.length;
}
