import { useState, useRef } from 'react';
import { api } from '../api';
import type { ObservationSubmit } from '../types';
import './ObservationForm.css';

// Build-time constant — never changes at runtime.
const STATIC_MODE = import.meta.env.VITE_STATIC_MODE === 'true';

const CATEGORIES: { key: string; label: string; icon: string }[] = [
  { key: 'dead_palm',        label: 'Palma muerta',  icon: '🌴' },
  { key: 'pest',             label: 'Plaga / picudo', icon: '🐛' },
  { key: 'drought_sign',     label: 'Sequía',         icon: '🌵' },
  { key: 'vandalism',        label: 'Vandalismo',     icon: '⚠️' },
  { key: 'irrigation_issue', label: 'Riego',          icon: '💧' },
  { key: 'damage',           label: 'Daño físico',    icon: '⚡' },
  { key: 'healthy',          label: 'Sana',           icon: '✅' },
  { key: 'flooding',         label: 'Inundación',     icon: '🌊' },
  { key: 'other',            label: 'Otro',           icon: '❓' },
];

interface Props {
  latLon: [number, number]; // [lat, lon]
  onClose: () => void;
  onObsCreated: () => void;
}

// ── Static-mode notice ────────────────────────────────────────────────────────
// Shown when VITE_STATIC_MODE=true (GitHub Pages / Netlify build).
// The write path requires the live backend — see docs/deployment.md.

function StaticNotice({ onClose }: { onClose: () => void }) {
  return (
    <div className="obs-form obs-form--static-notice" role="dialog" aria-modal="true">
      <div className="obs-form__header">
        <h2 className="obs-form__title">Observación ciudadana</h2>
        <button
          type="button"
          className="obs-form__dismiss"
          onClick={onClose}
          aria-label="Cerrar"
        >
          ✕
        </button>
      </div>
      <div className="obs-form__scroll">
        <p style={{ margin: '1rem 0 0.5rem', fontWeight: 600 }}>
          Esta versión es de solo lectura.
        </p>
        <p style={{ margin: '0 0 1rem', lineHeight: 1.5 }}>
          El envío de observaciones ciudadanas requiere el backend en vivo
          (Docker, Fly.io o Render). Consulta{' '}
          <a
            href="https://github.com/YOUR_ORG/observatorio-palmeral-elche/blob/main/docs/deployment.md"
            target="_blank"
            rel="noopener noreferrer"
          >
            docs/deployment.md
          </a>{' '}
          para desplegar la versión completa con funciones de escritura.
        </p>
      </div>
      <div className="obs-form__footer">
        <button type="button" className="obs-form__cancel-btn" onClick={onClose}>
          Cerrar
        </button>
      </div>
    </div>
  );
}

// ── Live-API form ─────────────────────────────────────────────────────────────

function ObservationFormLive({ latLon, onClose, onObsCreated }: Props) {
  const [lat, lon] = latLon;
  const [category, setCategory] = useState('');
  const [description, setDescription] = useState('');
  const [photoRef, setPhotoRef] = useState<string | null>(null);
  const [photoPreview, setPhotoPreview] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitted, setSubmitted] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  function handleFileChange(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setPhotoRef(file.name);
    setPhotoPreview(URL.createObjectURL(file));
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!category) { setError('Elige una categoría.'); return; }
    if (!description.trim()) { setError('La descripción es obligatoria.'); return; }

    const data: ObservationSubmit = {
      lat,
      lon,
      category,
      description: description.trim(),
      ...(photoRef ? { photo_ref: photoRef } : {}),
    };

    setSubmitting(true);
    setError(null);
    try {
      await api.submitObservation(data);
      setSubmitted(true);
      onObsCreated();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Error al enviar la observación.');
    } finally {
      setSubmitting(false);
    }
  }

  if (submitted) {
    return (
      <div className="obs-form obs-form--success" role="alert">
        <div className="obs-form__success-icon">✅</div>
        <h2 className="obs-form__success-title">¡Observación enviada!</h2>
        <p className="obs-form__success-body">
          Tu observación está pendiente de revisión. Aparecerá en el mapa
          una vez validada por el equipo del Observatorio.
        </p>
        <button className="obs-form__close-btn" onClick={onClose}>
          Cerrar
        </button>
      </div>
    );
  }

  return (
    <form className="obs-form" onSubmit={handleSubmit} noValidate>
      <div className="obs-form__header">
        <h2 className="obs-form__title">Nueva observación ciudadana</h2>
        <button
          type="button"
          className="obs-form__dismiss"
          onClick={onClose}
          aria-label="Cerrar formulario"
        >
          ✕
        </button>
      </div>

      <div className="obs-form__scroll">
        <div className="obs-form__coords">
          <span className="obs-form__coords-label">Ubicación:</span>
          <span className="obs-form__coords-value">
            {lat.toFixed(5)}, {lon.toFixed(5)}
          </span>
          <span className="obs-form__coords-hint">
            Haz clic en el mapa para reposicionar
          </span>
        </div>

        <fieldset className="obs-form__fieldset">
          <legend className="obs-form__legend">
            Categoría <span aria-hidden="true">*</span>
          </legend>
          <div className="obs-form__cat-grid" role="group" aria-label="Categoría de observación">
            {CATEGORIES.map((c) => (
              <button
                key={c.key}
                type="button"
                className={`obs-form__cat-btn${category === c.key ? ' obs-form__cat-btn--active' : ''}`}
                onClick={() => setCategory(c.key)}
                aria-pressed={category === c.key}
              >
                <span className="obs-form__cat-icon" aria-hidden="true">{c.icon}</span>
                <span className="obs-form__cat-label">{c.label}</span>
              </button>
            ))}
          </div>
        </fieldset>

        <div className="obs-form__field">
          <label className="obs-form__label" htmlFor="obs-description">
            Descripción <span aria-hidden="true">*</span>
          </label>
          <textarea
            id="obs-description"
            className="obs-form__textarea"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Describe lo que observas: número de palmas afectadas, síntomas visibles, fecha aproximada del daño…"
            maxLength={2000}
            rows={4}
            required
          />
          <div className="obs-form__char-count">{description.length}/2000</div>
        </div>

        <div className="obs-form__field">
          <span className="obs-form__label">Foto (opcional)</span>
          <div className="obs-form__photo-note">
            📷 La subida de fotos llegará próximamente. Por ahora se registra
            el nombre del archivo como referencia.
          </div>
          <div className="obs-form__photo-row">
            <button
              type="button"
              className="obs-form__photo-btn"
              onClick={() => fileInputRef.current?.click()}
            >
              {photoRef ? 'Cambiar foto' : 'Seleccionar foto'}
            </button>
            {photoRef && <span className="obs-form__photo-name">{photoRef}</span>}
          </div>
          <input
            ref={fileInputRef}
            type="file"
            accept="image/*"
            className="obs-form__file-input"
            onChange={handleFileChange}
            aria-label="Seleccionar foto"
          />
          {photoPreview && (
            <img
              src={photoPreview}
              alt="Vista previa de la foto seleccionada"
              className="obs-form__photo-preview"
            />
          )}
        </div>

        {error && (
          <div className="obs-form__error" role="alert">
            {error}
          </div>
        )}
      </div>

      <div className="obs-form__footer">
        <button
          type="button"
          className="obs-form__cancel-btn"
          onClick={onClose}
          disabled={submitting}
        >
          Cancelar
        </button>
        <button
          type="submit"
          className="obs-form__submit-btn"
          disabled={submitting}
        >
          {submitting ? 'Enviando…' : 'Enviar observación'}
        </button>
      </div>
    </form>
  );
}

// ── Default export — routes to static notice or live form ─────────────────────

export default function ObservationForm(props: Props) {
  if (STATIC_MODE) return <StaticNotice onClose={props.onClose} />;
  return <ObservationFormLive {...props} />;
}
