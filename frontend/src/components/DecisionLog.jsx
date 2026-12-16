import React, { useState } from 'react';

const TYPE_LABELS = {
  triage:          { label: 'Triage IA',       css: 'type-triage',          icon: '🔬', bgCss: 'type-triage-bg'  },
  routing:         { label: 'Routage IA',       css: 'type-routing',         icon: '🗺️', bgCss: 'type-routing-bg' },
  allocation:      { label: 'Allocation IA',    css: 'type-allocation',      icon: '🛏️', bgCss: 'type-alloc-bg'  },
  auto_admission:  { label: 'Admission Auto',   css: 'type-auto_admission',  icon: '✅', bgCss: 'type-admit-bg'  },
  manual_override: { label: 'Override Manuel',  css: 'type-manual_override', icon: '⚡', bgCss: 'type-manual-bg' },
  transfer:        { label: 'Transfert',        css: 'type-routing',         icon: '↗️', bgCss: 'type-routing-bg' },
};

function formatTs(ts) {
  if (!ts) return '—';
  if (typeof ts === 'number') {
    const ms = ts < 1e11 ? ts * 1000 : ts;
    return new Date(ms).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  }
  const cleanStr = String(ts).replace(' ', 'T');
  const d = new Date(cleanStr);
  if (isNaN(d.getTime())) return String(ts);
  return d.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

function DecisionEntry({ d }) {
  const [expanded, setExpanded] = useState(false);

  const typeInfo = TYPE_LABELS[d.decision_type] || {
    label: d.decision_type, css: 'type-triage', icon: '📋', bgCss: 'type-triage-bg',
  };

  // The reasoning comes as `reasoning` field from the DB (via get_recent_decisions)
  const reasoning = d.reasoning || d.reason || null;
  const decisionValue = d.decision_value || null;

  return (
    <div className="decision-entry">
      {/* ── Header row: type badge, patient name, timestamp ── */}
      <div className="decision-meta">
        <span>
          {typeInfo.icon}{' '}
          <span className={`decision-type-badge ${typeInfo.css}`}>{typeInfo.label}</span>
          {d.patient_name && (
            <span style={{ marginLeft: '6px', color: '#334155', fontWeight: 600 }}>
              — {d.patient_name}
            </span>
          )}
          {d.patient_severity && (
            <span style={{ marginLeft: '4px', color: '#64748b', fontSize: '0.68rem' }}>
              (Code {d.patient_severity})
            </span>
          )}
        </span>
        <span style={{ fontFamily: 'monospace', fontSize: '0.7rem', color: '#475569' }}>
          {formatTs(d.timestamp)}
        </span>
      </div>

      {/* ── Decision value (what was decided) ── */}
      {decisionValue && (
        <div className="decision-value">
          <span style={{ color: '#64748b', fontWeight: 500, fontSize: '0.72rem' }}>Décision :</span>
          {decisionValue}
        </div>
      )}

      {/* ── Reasoning justification block ── */}
      {reasoning && (
        <>
          <button
            onClick={() => setExpanded(e => !e)}
            style={{
              background: 'none', border: 'none', cursor: 'pointer',
              fontSize: '0.68rem', color: '#475569', padding: '1px 0',
              display: 'flex', alignItems: 'center', gap: '3px',
              fontFamily: 'inherit', marginTop: '3px',
            }}
          >
            <span style={{ transition: 'transform 0.15s', display: 'inline-block', transform: expanded ? 'rotate(90deg)' : 'rotate(0deg)' }}>▶</span>
            {expanded ? 'Masquer justification' : 'Voir justification agent'}
          </button>

          {expanded && (
            <div className={`decision-reasoning ${typeInfo.bgCss}`}>
              💬 {reasoning}
            </div>
          )}
        </>
      )}
    </div>
  );
}

export default function DecisionLog({ decisions }) {
  return (
    <div className="column-panel decisions-column">
      <div className="panel-header">
        <div className="panel-title">
          <span>🤖 Journal Décisions Agents</span>
          <span className="count-badge">{decisions.length}</span>
        </div>
        <div style={{ fontSize: '0.72rem', color: '#334155', fontWeight: 600 }}>Temps réel • IA Multi-Agent</div>
      </div>

      <div className="decisions-scroll">
        {decisions.length === 0 ? (
          <div style={{
            textAlign: 'center', padding: '2.5rem 1rem',
            color: '#334155', fontSize: '0.85rem',
          }}>
            <div style={{ fontSize: '2rem', marginBottom: '0.5rem' }}>🤖</div>
            Aucune décision agent enregistrée.<br />
            <span style={{ fontSize: '0.75rem', color: '#475569' }}>Admettez un patient pour activer le pipeline.</span>
          </div>
        ) : (
          decisions.map((d, i) => <DecisionEntry key={d.log_id ?? i} d={d} />)
        )}
      </div>
    </div>
  );
}
