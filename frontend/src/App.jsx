import React, { useState, useEffect, useCallback, useRef } from 'react';
import HeaderTelemetry from './components/HeaderTelemetry';
import KpiStrip from './components/KpiStrip';
import WaitingQueue from './components/WaitingQueue';
import BedGrid from './components/BedGrid';
import DecisionLog from './components/DecisionLog';
import AdmissionModal from './components/AdmissionModal';
import './index.css';

const API = 'http://localhost:8000';

async function apiFetch(path, options = {}) {
  const res = await fetch(`${API}${path}`, options);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || 'Erreur API');
  }
  return res.json();
}

export default function App() {
  /* ── State ── */
  const [status, setStatus] = useState(null);
  const [queue, setQueue] = useState([]);
  const [beds, setBeds] = useState(null);
  const [decisions, setDecisions] = useState([]);
  const [loading, setLoading] = useState(false);
  const [clockTime, setClockTime] = useState('');
  const [dateStr, setDateStr] = useState('');
  const [showAdmission, setShowAdmission] = useState(false);
  const [admitLoading, setAdmitLoading] = useState(false);
  const [admitAlert, setAdmitAlert] = useState(null);
  const [globalAlert, setGlobalAlert] = useState(null);
  const [apiOnline, setApiOnline] = useState(true);
  const pollRef = useRef(null);

  /* ── Clock ── */
  useEffect(() => {
    function tick() {
      const now = new Date();
      setClockTime(now.toLocaleTimeString('fr-FR'));
      setDateStr(now.toLocaleDateString('fr-FR', {
        weekday: 'long', day: '2-digit', month: 'long', year: 'numeric',
      }));
    }
    tick();
    const id = setInterval(tick, 1000);
    return () => clearInterval(id);
  }, []);

  /* ── Data Fetch ── */
  const fetchAll = useCallback(async (showSpinner = false) => {
    if (showSpinner) setLoading(true);
    try {
      const [s, q, b, d] = await Promise.all([
        apiFetch('/api/status'),
        apiFetch('/api/queue'),
        apiFetch('/api/beds'),
        apiFetch('/api/decisions?limit=60'),
      ]);
      setStatus(s);
      setQueue(q);
      setBeds(b);
      setDecisions(d);
      setApiOnline(true);
    } catch {
      setApiOnline(false);
    } finally {
      if (showSpinner) setLoading(false);
    }
  }, []);

  /* ── Auto-poll every 4 seconds ── */
  useEffect(() => {
    fetchAll(true);
    pollRef.current = setInterval(() => fetchAll(false), 4000);
    return () => clearInterval(pollRef.current);
  }, [fetchAll]);

  /* ── Auto-dismiss global alerts ── */
  useEffect(() => {
    if (!globalAlert) return;
    const t = setTimeout(() => setGlobalAlert(null), 5000);
    return () => clearTimeout(t);
  }, [globalAlert]);

  /* ── Actions ── */
  async function handleAdmit(formData) {
    setAdmitLoading(true);
    setAdmitAlert(null);
    try {
      const res = await apiFetch('/api/register', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(formData),
      });
      const dest = res.outcome?.resource_assignment?.resource_id || 'File d\'attente';
      setAdmitAlert({
        type: 'success',
        message: `✅ Patient admis — Affectation: ${dest}`,
      });
      await fetchAll(false);
      setTimeout(() => {
        setShowAdmission(false);
        setAdmitAlert(null);
      }, 2000);
    } catch (e) {
      setAdmitAlert({ type: 'error', message: `❌ ${e.message}` });
    } finally {
      setAdmitLoading(false);
    }
  }

  async function handleSeedDemo() {
    setLoading(true);
    try {
      const res = await apiFetch('/api/seed', { method: 'POST' });
      setGlobalAlert({
        type: 'success',
        message: `⚡ ${res.count} patients de démonstration injectés avec succès.`,
      });
      await fetchAll(false);
    } catch (e) {
      setGlobalAlert({ type: 'error', message: `❌ ${e.message}` });
    } finally {
      setLoading(false);
    }
  }

  async function handleClearAll() {
    setLoading(true);
    try {
      const res = await apiFetch('/api/clear', { method: 'POST' });
      setGlobalAlert({
        type: 'success',
        message: `🗑 Tableau réinitialisé — ${res.deleted_patients} patient(s) et ${res.deleted_decisions} décision(s) supprimés. Tous les lits sont libres.`,
      });
      await fetchAll(false);
    } catch (e) {
      setGlobalAlert({ type: 'error', message: `❌ ${e.message}` });
    } finally {
      setLoading(false);
    }
  }

  async function handleTransfer(patient, fromResourceId, toUnit) {
    try {
      await apiFetch('/api/transfer', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          patient_id: patient.patient_id,
          from_resource_id: fromResourceId,
          to_unit: toUnit,
        }),
      });
      setGlobalAlert({
        type: 'success',
        message: `↗ ${patient.name} transféré(e) vers ${toUnit}.`,
      });
      await fetchAll(false);
    } catch (e) {
      setGlobalAlert({ type: 'error', message: `❌ Transfert refusé: ${e.message}` });
    }
  }

  async function handleDischarge(resourceId) {
    try {
      await apiFetch('/api/discharge', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ resource_id: resourceId }),
      });
      setGlobalAlert({
        type: 'success',
        message: `✅ Lit ${resourceId} libéré — Prochain patient admis automatiquement si en attente.`,
      });
      await fetchAll(false);
    } catch (e) {
      setGlobalAlert({ type: 'error', message: `❌ ${e.message}` });
    }
  }

  /* ── Render ── */
  return (
    <div className="ed-app">
      <HeaderTelemetry
        clockTime={clockTime}
        dateStr={dateStr}
        onOpenAdmission={() => { setShowAdmission(true); setAdmitAlert(null); }}
        onSeedDemo={handleSeedDemo}
        onRefresh={() => fetchAll(true)}
        onClearAll={handleClearAll}
        loading={loading}
      />

      {/* API offline banner */}
      {!apiOnline && (
        <div className="alert-banner error" style={{ marginBottom: '1rem' }}>
          <span>🔴 API FastAPI hors ligne — Démarrez le serveur sur <code>localhost:8000</code></span>
        </div>
      )}

      {/* Global success / error flash */}
      {globalAlert && (
        <div className={`alert-banner ${globalAlert.type}`}>
          <span>{globalAlert.message}</span>
          <button
            onClick={() => setGlobalAlert(null)}
            style={{ background: 'none', border: 'none', color: 'inherit', cursor: 'pointer', fontSize: '1rem' }}
          >×</button>
        </div>
      )}

      <KpiStrip census={status?.census} units={status?.units} />

      <div className="trackboard-main">
        <WaitingQueue queue={queue} />
        <BedGrid beds={beds} onTransfer={handleTransfer} onDischarge={handleDischarge} />
        <DecisionLog decisions={decisions} />
      </div>

      {showAdmission && (
        <AdmissionModal
          onClose={() => setShowAdmission(false)}
          onSubmit={handleAdmit}
          loading={admitLoading}
          alert={admitAlert}
        />
      )}
    </div>
  );
}
