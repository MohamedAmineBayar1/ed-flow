import React from 'react';

export default function KpiStrip({ census, units }) {
  const waiting = census?.total_waiting ?? 0;
  const breaches = census?.sla_breaches ?? 0;
  const warnings = census?.sla_warning ?? 0;
  const occupied = census?.total_occupied ?? 0;
  const capacity = census?.total_capacity ?? 0;
  const rate = census?.occupancy_rate_percent ?? 0;

  const sauv = units?.SAUV || { occupied: 0, total: 4 };
  const box = units?.BOX || { occupied: 0, total: 4 };

  const sauvFull = sauv.occupied >= sauv.total;
  const boxFull = box.occupied >= box.total;

  return (
    <div className="kpi-strip">
      <div className={`kpi-card ${breaches > 0 ? 'danger' : warnings > 0 ? 'warning' : 'success'}`}>
        <div className="kpi-title">File d'Attente Triage (ESI)</div>
        <div className="kpi-value">
          {waiting} <span style={{ fontSize: '0.9rem', color: '#334155' }}>patients</span>
        </div>
        <div className="kpi-detail">
          {breaches > 0 ? (
            <span style={{ color: '#dc2626', fontWeight: 700 }}>🚨 {breaches} dépassement(s) SLA</span>
          ) : warnings > 0 ? (
            <span style={{ color: '#d97706', fontWeight: 700 }}>⚠️ {warnings} patient(s) proche limite SLA</span>
          ) : (
            <span style={{ color: '#15803d', fontWeight: 600 }}>🟢 Délais conformes aux cibles</span>
          )}
        </div>
      </div>

      <div className={`kpi-card ${rate >= 85 ? 'danger' : rate >= 65 ? 'warning' : 'success'}`}>
        <div className="kpi-title">Occupation Globale du Service</div>
        <div className="kpi-value">
          {occupied} <span style={{ fontSize: '1rem', color: '#334155' }}>/ {capacity}</span>
        </div>
        <div className="kpi-detail">
          Taux de charge lits: <b style={{ color: rate >= 85 ? '#dc2626' : '#0284c7' }}>{rate}%</b>
        </div>
      </div>

      <div className={`kpi-card ${sauvFull ? 'danger' : 'success'}`}>
        <div className="kpi-title">Déchocage Vital (SAUV)</div>
        <div className="kpi-value" style={{ color: sauvFull ? '#dc2626' : '#0f2137' }}>
          {sauv.occupied} / {sauv.total}
        </div>
        <div className="kpi-detail">
          {sauvFull ? (
            <span style={{ color: '#dc2626', fontWeight: 700 }}>🚨 SATURÉ — Attente obligatoire code 1</span>
          ) : (
            <span style={{ color: '#15803d', fontWeight: 600 }}>{sauv.total - sauv.occupied} lit(s) de réanimation libre(s)</span>
          )}
        </div>
      </div>

      <div className={`kpi-card ${boxFull ? 'warning' : 'success'}`}>
        <div className="kpi-title">Box Médecin (Consultation)</div>
        <div className="kpi-value" style={{ color: boxFull ? '#d97706' : '#0f2137' }}>
          {box.occupied} / {box.total}
        </div>
        <div className="kpi-detail">
          {boxFull ? (
            <span style={{ color: '#d97706', fontWeight: 700 }}>⚠️ Box pleins — File active</span>
          ) : (
            <span style={{ color: '#15803d', fontWeight: 600 }}>{box.total - box.occupied} box disponible(s)</span>
          )}
        </div>
      </div>
    </div>
  );
}
