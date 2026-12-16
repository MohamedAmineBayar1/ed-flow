import React from 'react';

function formatElapsed(minutes) {
  if (minutes < 1.0) return '< 1m';
  if (minutes < 60.0) return `${Math.floor(minutes)}m`;
  const h = Math.floor(minutes / 60);
  const m = Math.floor(minutes % 60);
  return `${h}h ${m < 10 ? '0' : ''}${m}m`;
}

export default function WaitingQueue({ queue }) {
  return (
    <div className="column-panel">
      <div className="panel-header">
        <div className="panel-title">
          <span>⏳ File d'Attente Triage</span>
          <span className="count-badge">{queue.length}</span>
        </div>
        <div style={{ fontSize: '0.72rem', color: '#334155', fontWeight: 600 }}>Tri par Priorité Agent</div>
      </div>

      <div className="queue-scroll">
        {queue.length === 0 ? (
          <div style={{ textAlign: 'center', padding: '2rem 1rem', color: '#475569', fontSize: '0.85rem' }}>
            Aucun patient en attente dans la file d'attente.
          </div>
        ) : (
          queue.map((p) => {
            const prio = p.triage_priority || p.severity;
            return (
              <div className="patient-card" key={p.patient_id}>
                <div className="patient-card-header">
                  <div>
                    <span className="patient-name">#{p.patient_id} {p.name}</span>
                    <span className="patient-age"> • {p.age} ans</span>
                  </div>
                  <span className={`pill-priority prio-p${prio}`}>Priorité {prio}</span>
                </div>

                <div className="patient-complaint">{p.chief_complaint}</div>

                <div className="patient-meta-row">
                  <div>
                    <span style={{ color: '#334155' }}>Gravité: </span>
                    <span style={{ fontWeight: 700, color: '#0f2137' }}>Code {p.severity}</span>
                    <span style={{ margin: '0 4px', color: '#64748b' }}>•</span>
                    <span style={{ color: '#0284c7', fontWeight: 600 }}>{p.primary_destination}</span>
                  </div>

                  <div>
                    {p.sla_status === 'BREACHED' ? (
                      <span className="pill-sla sla-breached">
                        🚨 SLA Dépassé ({formatElapsed(p.elapsed_wait_minutes)} / {p.target_sla_minutes}m)
                      </span>
                    ) : p.sla_status === 'WARNING' ? (
                      <span className="pill-sla sla-warning">
                        ⚠️ Limite ({formatElapsed(p.elapsed_wait_minutes)} / {p.target_sla_minutes}m)
                      </span>
                    ) : (
                      <span className="pill-sla sla-normal">
                        ⏱️ {formatElapsed(p.elapsed_wait_minutes)} / {p.target_sla_minutes}m
                      </span>
                    )}
                  </div>
                </div>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}
