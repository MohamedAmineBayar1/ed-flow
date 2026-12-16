import React, { useState } from 'react';

const SEVERITY_OPTIONS = [
  { value: 1, label: 'Code 1 — Urgence Vitale Immédiate (Déchocage)', color: '#dc2626' },
  { value: 2, label: 'Code 2 — Urgence Majeure (≤15 min)', color: '#d97706' },
  { value: 3, label: 'Code 3 — Urgence Relative (≤30 min)', color: '#b45309' },
  { value: 4, label: 'Code 4 — Peu Urgent (≤60 min)', color: '#15803d' },
  { value: 5, label: 'Code 5 — Non Urgent (≤2h)', color: '#334155' },
];

const SAMPLE_COMPLAINTS = [
  'Douleur thoracique constrictive irradiant dans le bras gauche',
  'Détresse respiratoire aiguë avec désaturation',
  'Choc anaphylactique post-piqûre',
  'Trauma crânien avec perte de connaissance',
  'Suspicion AVC — Déficit moteur hémicorps droit',
  'Douleur abdominale aiguë avec défense',
  'Crise convulsive généralisée',
  'Plaie profonde membre supérieur',
  'Entorse cheville avec impotence fonctionnelle',
  'Fièvre 40°C avec altération de l\'état général',
];

export default function AdmissionModal({ onClose, onSubmit, loading, alert }) {
  const [form, setForm] = useState({
    name: '',
    age: '',
    chief_complaint: '',
    severity: 3,
  });

  function handleChange(field, value) {
    setForm(prev => ({ ...prev, [field]: value }));
  }

  function handleSubmit(e) {
    e.preventDefault();
    if (!form.name.trim() || !form.chief_complaint.trim() || !form.age) return;
    onSubmit({
      name: form.name.trim(),
      age: parseInt(form.age, 10),
      chief_complaint: form.chief_complaint.trim(),
      severity: form.severity,
    });
  }

  const selectedSev = SEVERITY_OPTIONS.find(o => o.value === form.severity);

  return (
    <div className="modal-backdrop" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal-card">
        <div className="modal-header">
          <div className="modal-title">➕ Nouvelle Admission Patient</div>
          <button
            onClick={onClose}
            style={{
              background: 'none', border: 'none', color: '#334155',
              fontSize: '1.4rem', cursor: 'pointer', lineHeight: 1,
            }}
          >×</button>
        </div>

        {alert && (
          <div className={`alert-banner ${alert.type}`} style={{ marginBottom: '1rem' }}>
            <span>{alert.message}</span>
          </div>
        )}

        <form onSubmit={handleSubmit}>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem' }}>
            <div className="form-group">
              <label className="form-label">Nom complet *</label>
              <input
                id="admit-name"
                className="form-input"
                type="text"
                placeholder="Ex: Jean Dupont"
                value={form.name}
                onChange={e => handleChange('name', e.target.value)}
                required
                autoFocus
              />
            </div>

            <div className="form-group">
              <label className="form-label">Âge *</label>
              <input
                id="admit-age"
                className="form-input"
                type="number"
                placeholder="Ex: 58"
                min={1}
                max={125}
                value={form.age}
                onChange={e => handleChange('age', e.target.value)}
                required
              />
            </div>
          </div>

          <div className="form-group">
            <label className="form-label">Motif de consultation * </label>
            <textarea
              id="admit-complaint"
              className="form-textarea"
              rows={3}
              placeholder="Décrire le motif principal d'admission…"
              value={form.chief_complaint}
              onChange={e => handleChange('chief_complaint', e.target.value)}
              required
              style={{ resize: 'vertical' }}
            />
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '4px', marginTop: '6px' }}>
              {SAMPLE_COMPLAINTS.slice(0, 4).map(c => (
                <button
                  key={c}
                  type="button"
                  onClick={() => handleChange('chief_complaint', c)}
                  style={{
                    background: '#f1f5f9', border: '1px solid #cbd5e1',
                    color: '#1e293b', borderRadius: '4px',
                    fontSize: '0.7rem', padding: '3px 8px', cursor: 'pointer',
                    fontWeight: 500,
                  }}
                >{c.substring(0, 30)}…</button>
              ))}
            </div>
          </div>

          <div className="form-group">
            <label className="form-label">Niveau de Gravité (Code ESI) *</label>
            <select
              id="admit-severity"
              className="form-select"
              value={form.severity}
              onChange={e => handleChange('severity', parseInt(e.target.value, 10))}
              style={{ borderLeftColor: selectedSev?.color, borderLeftWidth: '4px' }}
            >
              {SEVERITY_OPTIONS.map(o => (
                <option key={o.value} value={o.value}>{o.label}</option>
              ))}
            </select>
            {selectedSev && (
              <div style={{
                marginTop: '6px', fontSize: '0.75rem',
                color: selectedSev.color, fontWeight: 600,
              }}>
                ● Priorité automatique assignée par l'agent TriageAI
              </div>
            )}
          </div>

          <div className="modal-footer">
            <button
              type="button"
              className="btn-modal-cancel"
              onClick={onClose}
              disabled={loading}
            >
              Annuler
            </button>
            <button
              type="submit"
              id="btn-submit-admission"
              className="btn-primary"
              disabled={loading || !form.name || !form.age || !form.chief_complaint}
            >
              {loading
                ? '⏳ Pipeline Agent en cours…'
                : '🚀 Admettre & Lancer Pipeline IA'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
