import React from 'react';

const UNIT_META = {
  SAUV: { label: 'SAUV — Déchocage Vital',       color: '#c62828', icon: '🔴' },
  BOX:  { label: 'BOX — Consultation Médecin',    color: '#ef6c00', icon: '🟠' },
  DESK: { label: 'DESK — Circuit Court',           color: '#1565c0', icon: '🔵' },
  UHD:  { label: 'UHD — Hospitalisation Courte',  color: '#6a1b9a', icon: '🟣' },
  USR:  { label: 'USR — Surveillance Rapprochée', color: '#00838f', icon: '🩵' },
};

const PRIORITY_COLORS = {
  1: '#d32f2f', 2: '#e65100', 3: '#b07800', 4: '#1b7d45', 5: '#5a7390',
};

function formatElapsed(minutes) {
  if (!minutes && minutes !== 0) return '—';
  if (minutes < 60) return `${Math.floor(minutes)}m`;
  const h = Math.floor(minutes / 60);
  const m = Math.floor(minutes % 60);
  return `${h}h ${m < 10 ? '0' : ''}${m}m`;
}

function BedSlot({ slot, onTransfer, onDischarge }) {
  const { resource_id, status, patient } = slot;
  const isOccupied = status === 'OCCUPIED' && patient;
  const isCritical = patient?.triage_priority === 1 || patient?.triage_priority === 2;

  if (!isOccupied) {
    return (
      <div className="bed-slot available" title={`Lit ${resource_id} disponible`}>
        <div style={{ fontSize: '1.2rem', marginBottom: '4px' }}>🛏️</div>
        <div style={{ fontSize: '0.72rem', fontWeight: 700, letterSpacing: '0.05em' }}>
          {resource_id}
        </div>
        <div style={{ fontSize: '0.65rem', marginTop: '4px' }}>Libre</div>
      </div>
    );
  }

  const prio = patient.triage_priority || patient.severity;
  const prioColor = PRIORITY_COLORS[prio] || '#64748b';

  return (
    <div className={`bed-slot occupied ${isCritical ? 'critical' : ''}`}
         style={{ borderLeftColor: prioColor }}>
      <div className="bed-slot-header">
        <span>{resource_id}</span>
        <span style={{
          background: `${prioColor}22`,
          color: prioColor,
          border: `1px solid ${prioColor}`,
          borderRadius: '3px',
          padding: '1px 5px',
          fontSize: '0.68rem',
          fontWeight: 800,
        }}>P{prio}</span>
      </div>

      <div className="bed-patient-name">{patient.name}</div>
      <div className="bed-meta-line">{patient.age} ans • {patient.chief_complaint}</div>
      <div className="bed-meta-line" style={{ color: '#0284c7', fontFamily: 'monospace', fontWeight: 600 }}>
        ⏱ {formatElapsed(patient.elapsed_treatment_minutes)}
      </div>
      {patient.secondary_destination && patient.secondary_destination !== 'EXIT' && (
        <div className="bed-meta-line" style={{ color: '#7c3aed', fontWeight: 600 }}>
          → {patient.secondary_destination}
        </div>
      )}

      <div className="bed-actions-row">
        {patient.secondary_destination && patient.secondary_destination !== 'EXIT' && (
          <button
            className="btn-slot-transfer"
            onClick={() => onTransfer(patient, resource_id, patient.secondary_destination)}
            title={`Transférer vers ${patient.secondary_destination}`}
          >
            ↗ Transférer
          </button>
        )}
        <button
          className="btn-slot-release"
          onClick={() => onDischarge(resource_id)}
          title="Libérer ce lit"
        >
          ✕ Libérer
        </button>
      </div>
    </div>
  );
}

export default function BedGrid({ beds, onTransfer, onDischarge }) {
  if (!beds) {
    return (
      <div className="column-panel" style={{ alignItems: 'center', justifyContent: 'center' }}>
        <div style={{ color: '#64748b', fontSize: '0.9rem' }}>Chargement des lits…</div>
      </div>
    );
  }

  const units = ['SAUV', 'BOX', 'DESK', 'UHD', 'USR'];

  return (
    <div className="column-panel">
      <div className="panel-header">
        <div className="panel-title">
          <span>🏨 Tableau de Bord Lit</span>
        </div>
        <div style={{ fontSize: '0.72rem', color: '#334155', fontWeight: 600 }}>
          État Temps-Réel par Unité Clinique
        </div>
      </div>

      <div className="units-scroll">
        {units.map((unit) => {
          const slots = beds[unit] || [];
          const occupied = slots.filter(s => s.status === 'OCCUPIED').length;
          const total = slots.length;
          const fillPct = total > 0 ? Math.round((occupied / total) * 100) : 0;
          const meta = UNIT_META[unit];
          const isSaturated = occupied >= total && total > 0;

          return (
            <div key={unit} className="unit-section">
              <div className="unit-header-bar">
                <div className="unit-title-group">
                  <span>{meta.icon}</span>
                  <span className="unit-name" style={{ color: meta.color }}>
                    {meta.label}
                  </span>
                  {isSaturated && (
                    <span style={{
                      background: '#fee2e2',
                      color: '#b91c1c',
                      border: '1px solid #f87171',
                      borderRadius: '3px',
                      fontSize: '0.65rem',
                      fontWeight: 800,
                      padding: '1px 5px',
                      animation: 'breach-blink 2s infinite',
                    }}>SATURÉ</span>
                  )}
                </div>
                <div className="unit-capacity-bar">
                  <span style={{ color: isSaturated ? '#dc2626' : '#334155', fontWeight: 700 }}>
                    {occupied}/{total}
                  </span>
                  <div style={{
                    width: '60px', height: '5px',
                    background: '#cbd5e1', borderRadius: '3px', overflow: 'hidden',
                  }}>
                    <div style={{
                      width: `${fillPct}%`,
                      height: '100%',
                      background: isSaturated ? '#dc2626' : meta.color,
                      borderRadius: '3px',
                      transition: 'width 0.4s ease',
                    }} />
                  </div>
                  <span style={{ fontSize: '0.72rem', color: '#334155', fontWeight: 600 }}>{fillPct}%</span>
                </div>
              </div>

              <div className="slots-grid">
                {slots.length === 0 ? (
                  <div style={{ color: '#475569', fontSize: '0.8rem', gridColumn: '1/-1', padding: '0.5rem 0' }}>
                    Aucun lit configuré pour cette unité.
                  </div>
                ) : (
                  slots.map(slot => (
                    <BedSlot
                      key={slot.resource_id}
                      slot={slot}
                      onTransfer={onTransfer}
                      onDischarge={onDischarge}
                    />
                  ))
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
