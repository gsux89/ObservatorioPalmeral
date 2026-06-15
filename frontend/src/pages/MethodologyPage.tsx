import './MethodologyPage.css';

interface Props {
  onBack: () => void;
}

export default function MethodologyPage({ onBack }: Props) {
  return (
    <div className="meth-page">
      {/* ── Navigation ── */}
      <nav className="meth-nav" aria-label="Navegación de la página">
        <button className="meth-back-btn" onClick={onBack} aria-label="Volver al mapa">
          ← Volver al mapa
        </button>
        <span className="meth-nav__title">Metodología y limitaciones</span>
      </nav>

      <main id="main-content" className="meth-content" tabIndex={-1}>

        {/* ── Aviso prominente ── */}
        <aside className="meth-callout meth-callout--warn" role="note" aria-label="Advertencia importante">
          <strong>Este sistema es una herramienta de apoyo a la decisión, no una alarma automatizada.</strong>{' '}
          Los índices son indicadores relativos basados en imágenes de satélite mensuales.
          Toda alerta debe confirmarse sobre el terreno antes de tomar medidas de gestión.
        </aside>

        {/* ── ¿Qué es el Observatorio? ── */}
        <section className="meth-section" aria-labelledby="sec-que-es">
          <h2 id="sec-que-es" className="meth-h2">¿Qué es el Observatorio?</h2>
          <p>
            El Observatorio del Palmeral de Elche utiliza imágenes de satélite para hacer un
            seguimiento mensual del estado de los huertos que componen el Palmeral, Patrimonio
            de la Humanidad de la UNESCO. El objetivo es detectar señales tempranas de estrés
            hídrico, térmico o pérdida de vitalidad antes de que sean visibles a simple vista,
            para que el equipo gestor pueda priorizar inspecciones de campo.
          </p>
          <p>
            El sistema no sustituye la observación directa ni el criterio de los técnicos:
            complementa y orienta dónde mirar primero.
          </p>
        </section>

        {/* ── ¿Cómo funciona el satélite? ── */}
        <section className="meth-section" aria-labelledby="sec-satelite">
          <h2 id="sec-satelite" className="meth-h2">¿Cómo se obtienen los datos?</h2>
          <p>
            Dos fuentes de satélite alimentan el sistema:
          </p>
          <ul className="meth-list">
            <li>
              <strong>Sentinel-2</strong> (Agencia Espacial Europea): imágenes ópticas de alta
              resolución (10–20 metros por píxel) para medir la vegetación y la humedad foliar
              mediante índices espectrales como el NDVI y el NDWI.
            </li>
            <li>
              <strong>Landsat 8/9</strong> (NASA/USGS): sensor térmico (resolución 30–100 m)
              para medir la temperatura de la superficie del suelo (LST), que refleja el estrés
              calórico de las palmas.
            </li>
          </ul>
          <p>
            Cada mes se descargan y procesan todas las escenas disponibles sobre el Palmeral.
            Los píxeles con nubes o sombras de nubes se descartan automáticamente. Con los
            píxeles válidos restantes se calcula el valor mediano del mes como representante
            del estado real de la vegetación.
          </p>
          <p>
            A continuación, para cada huerto se extrae el valor medio de los píxeles dentro
            de su polígono. Este valor se compara con la media histórica de los últimos tres
            años (la <em>línea de base</em>) para detectar anomalías.
          </p>
        </section>

        {/* ── Los cuatro indicadores ── */}
        <section className="meth-section" aria-labelledby="sec-indicadores">
          <h2 id="sec-indicadores" className="meth-h2">Los cuatro indicadores</h2>

          <div className="meth-indicator-grid">
            <div className="meth-indicator-card meth-indicator-card--ivp">
              <div className="meth-indicator-card__header">
                <span className="meth-indicator-card__code">IVP</span>
                <span className="meth-indicator-card__direction">↑ mayor valor = mejor</span>
              </div>
              <h3 className="meth-indicator-card__name">Índice de Vitalidad del Palmeral</h3>
              <p className="meth-indicator-card__desc">
                Mide la salud general de la vegetación combinando el verdor de las palmas
                (NDVI), su contenido en agua foliar (NDMI) y cómo se comparan con la misma
                época de años anteriores. Un valor bajo indica palmas menos verdes o con menos
                agua de lo habitual.
              </p>
            </div>

            <div className="meth-indicator-card meth-indicator-card--ieh">
              <div className="meth-indicator-card__header">
                <span className="meth-indicator-card__code">IEH</span>
                <span className="meth-indicator-card__direction meth-indicator-card__direction--stress">↑ mayor valor = más estrés</span>
              </div>
              <h3 className="meth-indicator-card__name">Índice de Estrés Hídrico</h3>
              <p className="meth-indicator-card__desc">
                Combina señales espectrales de humedad foliar (NDMI, NDRE) con anomalías de
                precipitación y humedad del suelo de ERA5. Valores altos indican que las palmas
                están experimentando déficit de agua por encima de lo normal.
              </p>
            </div>

            <div className="meth-indicator-card meth-indicator-card--iet">
              <div className="meth-indicator-card__header">
                <span className="meth-indicator-card__code">IET</span>
                <span className="meth-indicator-card__direction meth-indicator-card__direction--stress">↑ mayor valor = más estrés</span>
              </div>
              <h3 className="meth-indicator-card__name">Índice de Estrés Térmico</h3>
              <p className="meth-indicator-card__desc">
                Detecta cuánto más caliente está un huerto respecto a sus vecinos (anomalía
                espacial) y respecto a la misma época en años anteriores (anomalía temporal).
                Valores altos señalan superficies más calientes de lo esperado, lo que puede
                indicar estrés hídrico severo o pérdida de cobertura vegetal.
              </p>
            </div>

            <div className="meth-indicator-card meth-indicator-card--iep">
              <div className="meth-indicator-card__header">
                <span className="meth-indicator-card__code">IEP</span>
                <span className="meth-indicator-card__direction">↑ mayor valor = mejor</span>
              </div>
              <h3 className="meth-indicator-card__name">Índice de Estado del Palmeral</h3>
              <p className="meth-indicator-card__desc">
                Indicador compuesto que resume el estado global de cada huerto combinando IVP
                (40 %), IEH invertido (35 %) e IET invertido (25 %). Un valor por debajo de
                0,30 indica estado crítico y requiere atención inmediata.
              </p>
            </div>
          </div>

          <aside className="meth-callout meth-callout--info" role="note">
            <strong>Los índices son relativos, no absolutos.</strong> Un valor de 0,75 no
            significa que el huerto esté al 75 % de su capacidad: significa que está en el
            cuartil superior respecto a su propia historia y al resto del Palmeral. Comparar
            valores entre años distintos o con palmeras de otras regiones no tiene sentido sin
            recalibrar la línea de base.
          </aside>
        </section>

        {/* ── Las alertas ── */}
        <section className="meth-section" aria-labelledby="sec-alertas">
          <h2 id="sec-alertas" className="meth-h2">¿Cómo funciona el sistema de alertas?</h2>
          <p>
            El sistema evalúa automáticamente cuatro tipos de alerta cada mes para cada huerto:
          </p>
          <dl className="meth-alert-list">
            <div className="meth-alert-item">
              <dt className="meth-alert-item__type meth-alert-item__type--veg">Declive de vitalidad</dt>
              <dd>La vitalidad (IVP) ha caído de forma sostenida durante los últimos 3 meses,
              ya sea en magnitud total o en pendiente de descenso.</dd>
            </div>
            <div className="meth-alert-item">
              <dt className="meth-alert-item__type meth-alert-item__type--iet">Estrés térmico</dt>
              <dd>La temperatura superficial actual supera el umbral de alerta térmica (IET ≥ 0,65).</dd>
            </div>
            <div className="meth-alert-item">
              <dt className="meth-alert-item__type meth-alert-item__type--ieh">Estrés hídrico</dt>
              <dd>El estrés hídrico actual supera el umbral (IEH ≥ 0,60).</dd>
            </div>
            <div className="meth-alert-item">
              <dt className="meth-alert-item__type meth-alert-item__type--comp">Estado crítico</dt>
              <dd>El índice compuesto global es muy bajo (IEP ≤ 0,35), indicando deterioro
              simultáneo en varias dimensiones.</dd>
            </div>
          </dl>
          <p>
            Las alertas se ordenan por <strong>puntuación de prioridad</strong> = severidad ×
            confianza. Cuanto mayor es la incertidumbre de los datos (por ejemplo, por nubes),
            menor es la confianza y, por tanto, la puntuación — pero la alerta <em>no se
            suprime</em>, porque la verificación de campo es una respuesta válida a datos
            inciertos.
          </p>
        </section>

        {/* ── Limitaciones ── */}
        <section className="meth-section" aria-labelledby="sec-limitaciones">
          <h2 id="sec-limitaciones" className="meth-h2">Limitaciones importantes</h2>

          <div className="meth-limit-grid">
            <div className="meth-limit-card">
              <h3 className="meth-limit-card__title">
                <span aria-hidden="true">📐</span> Resolución espacial variable
              </h3>
              <p>
                Los indicadores de vegetación (IVP, IEH) tienen resolución de 10–20 m por
                píxel. El indicador térmico (IET) procede de Landsat con resolución efectiva
                de 100 m aunque se sirva a 30 m. <strong>Huertos pequeños (menos de 900 m²)
                pueden estar representados por un único píxel Landsat</strong>, lo que hace
                sus valores IET muy sensibles al ruido.
              </p>
            </div>

            <div className="meth-limit-card">
              <h3 className="meth-limit-card__title">
                <span aria-hidden="true">☁️</span> Nubes y vacíos de datos
              </h3>
              <p>
                Los meses de invierno (noviembre–febrero) pueden tener cobertura nubosa
                elevada. Cuando un huerto tiene pocos píxeles válidos en un mes, la
                <strong> incertidumbre del indicador sube</strong> y el badge de confianza
                cambia a "Verificar" o "No fiable". En estos casos, el dato puede no
                representar el estado real del huerto.
              </p>
            </div>

            <div className="meth-limit-card">
              <h3 className="meth-limit-card__title">
                <span aria-hidden="true">⏱</span> Datos mensuales, no en tiempo real
              </h3>
              <p>
                El pipeline se ejecuta una vez al mes con las escenas disponibles. Un evento
                de estrés que ocurra entre ejecuciones no aparecerá hasta el siguiente ciclo.
                El sistema no es apto para respuesta a emergencias en tiempo real.
              </p>
            </div>

            <div className="meth-limit-card">
              <h3 className="meth-limit-card__title">
                <span aria-hidden="true">🌡</span> Temperatura de la superficie, no del aire
              </h3>
              <p>
                IET mide la temperatura de la <em>superficie</em> (suelo + follaje), no la
                temperatura del aire. Los valores de LST pueden ser 10–20 °C más altos que la
                temperatura ambiental en días soleados. Las comparaciones absolutas entre
                huertos son válidas; las absolutas con datos meteorológicos, no.
              </p>
            </div>

            <div className="meth-limit-card">
              <h3 className="meth-limit-card__title">
                <span aria-hidden="true">⚠</span> Umbrales no validados
              </h3>
              <p>
                Los umbrales de alerta (IET ≥ 0,65; IEH ≥ 0,60; IEP ≤ 0,35) son estimaciones
                ecológicas calibradas para <em>Phoenix dactylifera</em> en clima mediterráneo
                árido. <strong>No se han validado todavía contra inspecciones de campo
                sistemáticas.</strong> La tasa de falsos positivos es desconocida. Durante las
                primeras temporadas, trate todas las alertas como hipótesis que requieren
                confirmación visual.
              </p>
            </div>

            <div className="meth-limit-card">
              <h3 className="meth-limit-card__title">
                <span aria-hidden="true">📊</span> Período mínimo de histórico
              </h3>
              <p>
                Las anomalías (componente de tendencia del IVP y del IET) requieren al menos
                12 meses de datos previos para ser fiables. En el primer año de operación, los
                indicadores se basan principalmente en valores absolutos del mes en curso, no
                en comparaciones históricas.
              </p>
            </div>
          </div>
        </section>

        {/* ── Descargas ── */}
        <section className="meth-section" aria-labelledby="sec-descargas">
          <h2 id="sec-descargas" className="meth-h2">Datos y descargas</h2>
          <p>
            Todos los datos generados por el pipeline son de acceso libre bajo licencia
            CC-BY 4.0. Están disponibles en formatos estándar SIG:
          </p>
          <ul className="meth-list">
            <li>
              <strong>GeoJSON</strong>: datos de indicadores por período vía{' '}
              <code>/api/layers/indicators/{'{CÓDIGO}'}/{'{YYYY-MM}'}</code>
            </li>
            <li>
              <strong>GeoPackage</strong>: formato SIG completo con geometría y todos los
              atributos, en <code>data/outputs/indicators/</code>
            </li>
            <li>
              <strong>CSV de alertas</strong>: vía{' '}
              <code>/api/downloads/alerts/{'{YYYY-MM}'}/priority_zones</code>
            </li>
            <li>
              <strong>Parquet</strong>: tablas tabulares por indicador para análisis en Python/R
            </li>
          </ul>
          <p>
            Consulte la{' '}
            <a href="/docs" target="_blank" rel="noopener noreferrer">
              documentación de la API REST
            </a>{' '}
            para la referencia completa de endpoints.
          </p>
        </section>

        {/* ── Atribución ── */}
        <section className="meth-section meth-section--attribution" aria-labelledby="sec-atribucion">
          <h2 id="sec-atribucion" className="meth-h2">Fuentes de datos</h2>
          <ul className="meth-list meth-list--attribution">
            <li>Imágenes ópticas: Copernicus Sentinel-2, ESA. Licencia gratuita.</li>
            <li>Temperatura superficial: Landsat 8/9 C2 L2, NASA/USGS. Dominio público.</li>
            <li>Clima: ERA5-Land (ECMWF/Copernicus), 0,1° · mensual. CC-BY 4.0.</li>
            <li>Precipitación: CHIRPS v2 (UCSB/USAID), ~5 km · mensual. CC-BY 4.0.</li>
            <li>Polígonos de huertos: Ajuntament d'Elx / UNESCO Palmeral de Elche.</li>
          </ul>
        </section>
      </main>
    </div>
  );
}
