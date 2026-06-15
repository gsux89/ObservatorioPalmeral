import './Landing.css';

interface Props {
  onEnter: () => void;
  onMethodology?: () => void;
}

export default function Landing({ onEnter, onMethodology }: Props) {
  return (
    <div className="landing">
      {/* ── Header ── */}
      <header className="landing__header">
        <span className="landing__logo" aria-hidden="true">🌴</span>
        <span className="landing__site-name">Observatorio del Palmeral de Elche</span>
      </header>

      <main className="landing__main">
        {/* ── Hero ── */}
        <section className="landing__hero">
          <h1 className="landing__hero-title">
            Seguimiento por satélite del<br />
            Palmeral de Elche
          </h1>
          <p className="landing__hero-sub">
            Una plataforma cívica de teledetección para monitorizar la salud de la vegetación,
            el estrés hídrico y las anomalías térmicas del Palmeral de Elche —
            Patrimonio Mundial UNESCO desde 2000.
          </p>
          <button className="landing__cta" onClick={onEnter}>
            Explorar el mapa →
          </button>
        </section>

        {/* ── Indicators explained ── */}
        <section className="landing__section">
          <h2 className="landing__section-title">¿Qué mide el Observatorio?</h2>
          <p className="landing__section-intro">
            Cada mes, imágenes de los satélites Sentinel-2 y Landsat se procesan
            automáticamente para calcular cuatro indicadores por cada parcela (<em>huerto</em>)
            del palmeral.
          </p>

          <div className="landing__cards">
            <div className="landing__card">
              <div className="landing__card-code">IVP</div>
              <h3 className="landing__card-title">Índice de Vitalidad</h3>
              <p className="landing__card-body">
                Mide la actividad fotosintética a partir del NDVI y el NDMI
                (índice de agua foliar). Un valor alto indica palmas con buen
                desarrollo vegetativo.
              </p>
              <span className="landing__card-direction landing__card-direction--up">
                ↑ Mayor = más saludable
              </span>
            </div>

            <div className="landing__card">
              <div className="landing__card-code">IEH</div>
              <h3 className="landing__card-title">Estrés Hídrico</h3>
              <p className="landing__card-body">
                Combina el NDWI espectral con anomalías de precipitación ERA5.
                Detecta parcelas con déficit hídrico antes de que los síntomas
                sean visibles a simple vista.
              </p>
              <span className="landing__card-direction landing__card-direction--down">
                ↑ Mayor = más estrés hídrico
              </span>
            </div>

            <div className="landing__card">
              <div className="landing__card-code">IET</div>
              <h3 className="landing__card-title">Estrés Térmico</h3>
              <p className="landing__card-body">
                Detecta anomalías de temperatura superficial (LST) con datos
                Landsat. Identifica parcelas que absorben más calor urbano que
                su entorno histórico.
              </p>
              <span className="landing__card-direction landing__card-direction--down">
                ↑ Mayor = mayor anomalía térmica
              </span>
            </div>

            <div className="landing__card landing__card--highlight">
              <div className="landing__card-code">IEP</div>
              <h3 className="landing__card-title">Estado del Palmeral</h3>
              <p className="landing__card-body">
                Indicador compuesto que combina IVP, IEH e IET con pesos
                calibrados (40 % vitalidad, 35 % estrés hídrico, 25 % estrés
                térmico). Es el resumen de estado de cada huerto.
              </p>
              <span className="landing__card-direction landing__card-direction--up">
                ↑ Mayor = mejor estado general
              </span>
            </div>
          </div>
        </section>

        {/* ── Uncertainty disclaimer ── */}
        <section className="landing__disclaimer">
          <h2 className="landing__disclaimer-title">
            Herramienta de apoyo a la decisión — no un sistema de medición certificado
          </h2>
          <p>
            Los indicadores son estimaciones derivadas de imágenes de satélite.
            Incorporan incertidumbre debida a la cobertura nubosa, la corrección
            atmosférica y la resolución espacial (10–30 m/píxel). Cada registro
            incluye un valor de incertidumbre [0–1]: registros con incertidumbre
            superior a 0,40 se marcan como <em>no fiables</em> y deben
            verificarse en campo antes de tomar decisiones de gestión.
          </p>
          <p>
            Los resultados no sustituyen la inspección directa ni la opinión de
            expertos agronómicos o del servicio de parques del Ajuntament d'Elx.
          </p>
        </section>

        {/* ── Secondary CTA ── */}
        <div className="landing__footer-cta">
          <button className="landing__cta" onClick={onEnter}>
            Explorar el mapa →
          </button>
        </div>
      </main>

      <footer className="landing__footer">
        <p>
          Datos EO: Sentinel-2 (Copernicus), Landsat (USGS), ERA5 (CDS) ·
          Código fuente: EUPL-1.2 · Basemap: OpenFreeMap / OpenStreetMap contributors
        </p>
        {onMethodology && (
          <p>
            <button className="landing__footer-link" onClick={onMethodology}>
              Metodología y limitaciones →
            </button>
          </p>
        )}
      </footer>
    </div>
  );
}
