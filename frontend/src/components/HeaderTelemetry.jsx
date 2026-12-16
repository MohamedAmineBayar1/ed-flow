import React, { useState } from 'react';

export default function HeaderTelemetry({
  clockTime,
  dateStr,
  onOpenAdmission,
  onSeedDemo,
  onRefresh,
  onClearAll,
  loading,
}) {
  const [confirmClear, setConfirmClear] = useState(false);

  function handleClearClick() {
    if (confirmClear) {
      onClearAll();
      setConfirmClear(false);
    } else {
      setConfirmClear(true);
      // Auto-cancel confirmation after 4 seconds
      setTimeout(() => setConfirmClear(false), 4000);
    }
  }

  return (
    <header className="telemetry-header">
      <div className="brand-section">
        <div className="hospital-icon">🏥</div>
        <div>
          <div className="brand-title">Urgences Hospitalières</div>
          <div className="brand-subtitle">
            <span className="live-beacon"></span>
            Telemetry &amp; Multi-Agent Bed Orchestration Layer
          </div>
        </div>
      </div>

      <div style={{ textAlign: 'center' }}>
        <div style={{ fontSize: '0.72rem', color: '#94a3b8', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
          {dateStr || 'Direct Live Ops'}
        </div>
        <div className="clock-display">{clockTime || '00:00:00'}</div>
      </div>

      <div className="header-actions">
        <button
          className="btn-secondary"
          onClick={onRefresh}
          disabled={loading}
          title="Actualiser manuellement"
        >
          {loading ? '...' : '🔄 Actualiser'}
        </button>
        <button
          className="btn-secondary"
          onClick={onSeedDemo}
          disabled={loading}
          title="Générer des cas cliniques réalistes"
        >
          ⚡ Patients Démo
        </button>
        <button
          id="btn-clear-board"
          onClick={handleClearClick}
          disabled={loading}
          title="Effacer tous les patients et réinitialiser les lits"
          style={{
            background: confirmClear
              ? 'linear-gradient(135deg, #dc2626 0%, #b91c1c 100%)'
              : 'rgba(239, 68, 68, 0.12)',
            color: confirmClear ? '#ffffff' : '#f87171',
            border: `1px solid ${confirmClear ? '#ef4444' : 'rgba(239,68,68,0.35)'}`,
            borderRadius: '8px',
            padding: '0.6rem 1rem',
            fontSize: '0.85rem',
            fontWeight: 700,
            cursor: 'pointer',
            transition: 'all 0.2s ease',
            animation: confirmClear ? 'breach-blink 1s infinite' : 'none',
          }}
        >
          {confirmClear ? '⚠️ Confirmer Reset ?' : '🗑 Réinitialiser'}
        </button>
        <button className="btn-primary" onClick={onOpenAdmission} id="btn-open-admission">
          ➕ Nouvelle Admission
        </button>
      </div>
    </header>
  );
}
