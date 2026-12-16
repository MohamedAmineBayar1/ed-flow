import { useEffect, useMemo, useState } from 'react'
import { getBenchmark } from '../api.js'
import { Card } from '../components/Card.jsx'
import { CiBar } from '../components/CiBar.jsx'
import { LevelBadge } from '../components/LevelBadge.jsx'
import { fmtChange, fmtMin, fmtPct } from '../format.js'

const ORDER = ['normal_weekday', 'weekend', 'morning_peak', 'night_shift', 'low_volume', 'flu_surge', 'heat_wave', 'mci_small', 'mci_large', 'staff_sickness', 'triage_absent', 'imaging_downtime', 'bed_block', 'boarding_crisis', 'flu_plus_bed_block']
const LEVELS = ['1', '2', '3A', '3B', '4', '5']
const CHART_METRICS = [
  ['door_to_doctor_mean', 'Door-to-doctor'], ['door_to_triage_mean', 'Door-to-triage'],
  ['within_target_critical', '% critical within target'], ['lwbs_rate', 'LWBS'], ['boarding_mean', 'Boarding'],
]
const COLUMNS = [
  ['door_to_doctor_mean', 'Avg wait (door-to-doctor)', 'min', true],
  ['door_to_triage_mean', 'Time to triage', 'min', true],
  ['within_target_critical', '% critical within target', 'pct', false],
  ['lwbs_rate', 'LWBS', 'pct', true], ['boarding_mean', 'Boarding', 'min', true],
]

const tableStyle = { borderCollapse: 'collapse', width: '100%', minWidth: 1120, fontSize: '.83rem' }
const thStyle = { padding: '11px 12px', textAlign: 'left', borderBottom: '1px solid var(--border)', color: 'var(--muted)', whiteSpace: 'nowrap', verticalAlign: 'bottom' }
const tdStyle = { padding: '12px', borderBottom: '1px solid var(--border)', verticalAlign: 'top' }

function formatSigned(value, kind) {
  if (value == null || !Number.isFinite(value)) return '–'
  const body = kind === 'pct' ? `${(Math.abs(value) * 100).toFixed(1)} pts` : fmtMin(Math.abs(value))
  return `${value < 0 ? '−' : value > 0 ? '+' : ''}${body}`
}

function ChangeCell({ metric, kind, lowerIsBetter }) {
  if (!metric) return <span style={{ color: 'var(--muted)' }}>–</span>
  const significant = metric.significant === true
  const improvement = metric.diff?.mean != null && (lowerIsBetter ? metric.diff.mean < 0 : metric.diff.mean > 0)
  const color = !significant ? 'var(--muted)' : improvement ? '#15803d' : '#b91c1c'
  const mean = formatSigned(metric.diff?.mean, kind)
  const ci = metric.diff?.ci
  const interval = ci == null || !Number.isFinite(ci) ? '' : ` ± ${kind === 'pct' ? fmtPct(ci).replace('%', '') : fmtMin(ci).replace(' min', '')}`
  const relative = kind === 'min' ? fmtChange(metric.rel_change?.mean, metric.rel_change?.ci) : null
  return <div style={{ color, fontWeight: 600, whiteSpace: 'nowrap' }}>{mean}{interval}{relative && relative !== '–' && <small style={{ display: 'block', fontWeight: 500 }}>{relative}</small>}{!significant && <small style={{ display: 'block', fontWeight: 400 }}>not significant</small>}</div>
}

function MetricCell({ scenario, name, kind, lowerIsBetter }) {
  const metric = scenario.metrics?.[name]
  const fixed = metric?.fixed?.mean
  const agents = metric?.agents?.mean
  const fmt = kind === 'pct' ? fmtPct : fmtMin
  return (
    <td style={tdStyle}>
      <div style={{ color: 'var(--muted)', whiteSpace: 'nowrap' }}>Fixed {fmt(fixed)}</div>
      <div style={{ whiteSpace: 'nowrap', marginTop: 3 }}>Agents {fmt(agents)}</div>
      <div style={{ marginTop: 7 }}><ChangeCell metric={metric} kind={kind} lowerIsBetter={lowerIsBetter} /></div>
    </td>
  )
}

function LevelTable({ scenario }) {
  return (
    <div style={{ overflowX: 'auto' }}>
      <table style={{ ...tableStyle, minWidth: 560 }}>
        <thead><tr>{['Level', 'Fixed', 'Agents', 'Change'].map((label) => <th key={label} style={thStyle}>{label}</th>)}</tr></thead>
        <tbody>{LEVELS.map((level) => {
          const metric = scenario?.metrics?.[`door_to_doctor_by_level.${level}`]
          return <tr key={level}>
            <td style={tdStyle}><LevelBadge level={level} /></td>
            <td style={tdStyle}>{fmtMin(metric?.fixed?.mean)}</td>
            <td style={tdStyle}>{fmtMin(metric?.agents?.mean)}</td>
            <td style={tdStyle}><ChangeCell metric={metric} kind="min" lowerIsBetter /></td>
          </tr>
        })}</tbody>
      </table>
    </div>
  )
}

export default function Benchmark() {
  const [report, setReport] = useState(null)
  const [error, setError] = useState(null)
  const [chartMetric, setChartMetric] = useState(CHART_METRICS[0][0])
  const [selectedKey, setSelectedKey] = useState('normal_weekday')

  useEffect(() => {
    let active = true
    getBenchmark().then((data) => { if (active) setReport(data) }).catch((err) => { if (active) setError(err) })
    return () => { active = false }
  }, [])

  const scenarios = useMemo(() => {
    if (!report?.scenarios) return []
    return Object.entries(report.scenarios).map(([key, value]) => ({ key, ...value })).sort((a, b) => {
      const ai = ORDER.indexOf(a.key), bi = ORDER.indexOf(b.key)
      return (ai < 0 ? ORDER.length : ai) - (bi < 0 ? ORDER.length : bi) || a.key.localeCompare(b.key)
    })
  }, [report])
  const selected = scenarios.find((scenario) => scenario.key === selectedKey) ?? scenarios[0]

  if (error) return <section className="page-content"><Card title="Benchmark report">{error.status === 404 ? <p style={{ margin: 0 }}>No benchmark yet: run <code>python -m edflow.benchmark --seeds reporting</code></p> : <p style={{ margin: 0 }}>{error.message || 'Unable to load benchmark.'}</p>}</Card></section>
  if (!report) return <section className="page-content"><Card title="Benchmark report"><p style={{ margin: 0, color: 'var(--muted)' }}>Loading benchmark…</p></Card></section>

  const seeds = Array.isArray(report.seeds) ? report.seeds : []
  const seedLabel = `${report.seed_set === 'reporting' ? 'Reporting' : report.seed_set === 'tuning' ? 'Tuning' : 'Custom'} seeds ${seeds.length ? `${seeds[0]}–${seeds[seeds.length - 1]} (${seeds.length})` : '–'}`
  const created = report.created_at ? new Date(report.created_at).toLocaleString() : '–'

  return (
    <section className="page-content" style={{ display: 'grid', gap: 18 }}>
      <Card title="Benchmark report">
        <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: 16 }}>
          <div>
            <p style={{ margin: '0 0 6px', fontWeight: 600 }}>{seedLabel}</p>
            <p style={{ margin: 0, color: 'var(--muted)' }}>{report.days ?? '–'} days · commit {report.git_commit ? String(report.git_commit).slice(0, 8) : 'unknown'} · {created}</p>
          </div>
          <div style={{ color: 'var(--muted)' }}>Warm-up {report.warmup_min ?? '–'} min</div>
        </div>
        {report.git_dirty && <p role="status" style={{ margin: '14px 0 0', color: '#b45309', fontWeight: 600 }}>⚠ generated from uncommitted code</p>}
        {report.seed_set === 'tuning' && <p style={{ margin: '10px 0 0', color: '#b45309' }}>Tuning seeds: not for reporting</p>}
      </Card>

      <Card title="Scenario comparison">
        {scenarios.length ? <div style={{ overflowX: 'auto' }}><table style={tableStyle}>
          <thead><tr><th style={thStyle}>Scenario</th>{COLUMNS.map(([, label]) => <th key={label} style={{ ...thStyle, whiteSpace: 'normal', minWidth: 175 }}>{label}<small style={{ display: 'block', fontWeight: 400 }}>Fixed · Agents · change ± CI</small></th>)}</tr></thead>
          <tbody>{scenarios.map((scenario) => <tr key={scenario.key}>
            <td style={tdStyle}><button type="button" onClick={() => setSelectedKey(scenario.key)} style={{ border: 0, padding: 0, background: 'transparent', color: 'var(--accent)', font: 'inherit', fontWeight: 600, textAlign: 'left', cursor: 'pointer' }}>{scenario.title || scenario.key}</button></td>
            {COLUMNS.map(([name, , kind, lowerIsBetter]) => <MetricCell key={name} scenario={scenario} name={name} kind={kind} lowerIsBetter={lowerIsBetter} />)}
          </tr>)}</tbody>
        </table></div> : <p style={{ margin: 0, color: 'var(--muted)' }}>No scenarios in this benchmark.</p>}
      </Card>

      <Card title="Relative change by scenario" actions={<label style={{ color: 'var(--muted)', fontSize: '.85rem' }}>Metric&nbsp; <select value={chartMetric} onChange={(event) => setChartMetric(event.target.value)} style={{ padding: '6px 8px', border: '1px solid var(--border)', borderRadius: 5, background: 'var(--card)', color: 'var(--text)' }}>{CHART_METRICS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>}>
        <CiBar scenarios={scenarios} metric={chartMetric} lowerIsBetter={chartMetric !== 'within_target_critical'} />
      </Card>

      <Card title="Door-to-doctor by FRENCH level" actions={<label style={{ color: 'var(--muted)', fontSize: '.85rem' }}>Scenario&nbsp; <select value={selected?.key ?? ''} onChange={(event) => setSelectedKey(event.target.value)} style={{ padding: '6px 8px', border: '1px solid var(--border)', borderRadius: 5, background: 'var(--card)', color: 'var(--text)' }}>{scenarios.map((scenario) => <option key={scenario.key} value={scenario.key}>{scenario.title || scenario.key}</option>)}</select></label>}>
        <details open>
          <summary style={{ cursor: 'pointer', color: 'var(--accent)', marginBottom: 14 }}>Door-to-doctor by FRENCH level</summary>
          <LevelTable scenario={selected} />
        </details>
      </Card>
    </section>
  )
}
