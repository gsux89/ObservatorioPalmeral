import { useCallback } from 'react';
import type { GeoJSONFeatureCollection, IndicatorCode } from '../types';
import { formatPeriodFull } from '../utils';
import './DownloadsSection.css';

const STATIC_MODE = import.meta.env.VITE_STATIC_MODE === 'true';

interface Props {
  selectedCode: IndicatorCode;
  selectedPeriod: string | null;
  indicatorGeoJSON: GeoJSONFeatureCollection | null;
}

function downloadBlob(content: string, filename: string, mime: string) {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export default function DownloadsSection({
  selectedCode,
  selectedPeriod,
  indicatorGeoJSON,
}: Props) {
  const handleGeoJSON = useCallback(() => {
    if (!indicatorGeoJSON) return;
    const content = JSON.stringify(indicatorGeoJSON, null, 2);
    downloadBlob(
      content,
      `palmeral_${selectedCode}_${selectedPeriod ?? 'datos'}.geojson`,
      'application/geo+json'
    );
  }, [indicatorGeoJSON, selectedCode, selectedPeriod]);

  const handleCSV = useCallback(() => {
    if (!indicatorGeoJSON) return;
    const rows: string[] = [
      'unit_id,period,indicator_code,value,value_normalized,uncertainty,is_reliable',
    ];
    for (const f of indicatorGeoJSON.features) {
      const p = f.properties as Record<string, unknown>;
      rows.push(
        [
          p['unit_id'] ?? '',
          p['period'] ?? selectedPeriod ?? '',
          p['indicator_code'] ?? selectedCode,
          p['value'] ?? '',
          p['value_normalized'] ?? '',
          p['uncertainty'] ?? '',
          p['is_reliable'] ?? '',
        ].join(',')
      );
    }
    downloadBlob(
      rows.join('\n'),
      `palmeral_${selectedCode}_${selectedPeriod ?? 'datos'}.csv`,
      'text/csv'
    );
  }, [indicatorGeoJSON, selectedCode, selectedPeriod]);

  // The alerts CSV download hits a live API endpoint — not available in static mode.
  const alertsCsvUrl =
    !STATIC_MODE && selectedPeriod
      ? `/api/downloads/alerts/${selectedPeriod}/priority_zones`
      : null;

  const periodLabel = selectedPeriod ? formatPeriodFull(selectedPeriod) : 'período actual';

  return (
    <section className="dl-section" aria-labelledby="dl-title">
      <h3 className="dl-title" id="dl-title">
        Descargar datos
      </h3>
      <p className="dl-desc">{periodLabel} · {selectedCode}</p>

      <div className="dl-buttons">
        <button
          className="dl-btn"
          onClick={handleGeoJSON}
          disabled={!indicatorGeoJSON}
          aria-label={`Descargar GeoJSON del indicador ${selectedCode} para ${periodLabel}`}
        >
          <span className="dl-btn__icon" aria-hidden="true">⬇</span>
          GeoJSON
        </button>

        <button
          className="dl-btn"
          onClick={handleCSV}
          disabled={!indicatorGeoJSON}
          aria-label={`Descargar CSV del indicador ${selectedCode} para ${periodLabel}`}
        >
          <span className="dl-btn__icon" aria-hidden="true">⬇</span>
          CSV
        </button>

        {alertsCsvUrl && (
          <a
            className="dl-btn dl-btn--link"
            href={alertsCsvUrl}
            download={`alertas_${selectedPeriod}.csv`}
            aria-label={`Descargar CSV de alertas para ${periodLabel}`}
          >
            <span className="dl-btn__icon" aria-hidden="true">⬇</span>
            Alertas CSV
          </a>
        )}
      </div>

      <p className="dl-note">
        GeoPackage y formatos avanzados disponibles vía{' '}
        <a href="/docs" target="_blank" rel="noopener noreferrer">
          API REST
        </a>
        .
      </p>
    </section>
  );
}
