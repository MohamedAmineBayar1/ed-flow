import { useEffect, useMemo, useReducer, useRef, useState } from 'react'
import { createControl, getScenarios, openStream, pause, resume, setSpeed } from '../api.js'
import { runReducer, initialRunState } from '../state/runReducer.js'
import { columnItems, formatClock } from '../controlFormat.js'
import { UnitColumn } from '../components/UnitColumn.jsx'
import { SuggestionCard } from '../components/SuggestionCard.jsx'

const KPI_FIELDS = [
  ['waiting_count', 'Waiting'], ['door_to_doctor', 'Door to doctor'], ['door_to_triage', 'Door to triage'],
  ['critical_within_target_pct', '% critical within target'], ['lwbs', 'LWBS'],
]

export function ControlRoom() {
  const [state, dispatch] = useReducer(runReducer, undefined, initialRunState)
  const [scenarios, setScenarios] = useState([])
  const [scenario, setScenario] = useState('normal_weekday')
  const [seed, setSeed] = useState(101)
  const [speed, setSpeedValue] = useState(5)
  const [runId, setRunId] = useState(null)
  const [error, setError] = useState('')
  const streamRef = useRef(null)
  useEffect(() => { getScenarios().then((items) => setScenarios(Array.isArray(items) ? items : (items?.scenarios ?? []))).catch(() => {}) }, [])
  useEffect(() => () => streamRef.current?.close(), [])

  async function start() {
    streamRef.current?.close()
    streamRef.current = null
    setRunId(null); setError(''); dispatch({ type: 'reset' })
    try {
      const created = await createControl({ scenario, seed: Number(seed), speed: Number(speed) })
      setRunId(created.run_id)
      streamRef.current = openStream(created.run_id, (tick) => dispatch({ type: 'tick', tick }), (code) => {
        if (code === 4404) setError('Run expired, start a new one')
      })
    } catch (err) { setError(err.message || 'Unable to start run') }
  }
  async function togglePause() {
    if (!runId) return
    try { if (state.paused) await resume(runId); else await pause(runId) }
    catch (err) { setError(err.message || 'Unable to update run') }
  }
  async function changeSpeed(value) {
    setSpeedValue(Number(value))
    if (runId) try { await setSpeed(runId, Number(value)) } catch (err) { setError(err.message || 'Unable to change speed') }
  }

  const columns = useMemo(() => columnItems(state.queue, state.occupancy), [state.queue, state.occupancy])
  return <div className="control-room">
    <header className="cr-toolbar">
      <label>Scenario<select value={scenario} onChange={(e) => setScenario(e.target.value)}>{!scenarios.some((item) => (item.id ?? item.name) === scenario) && <option value="normal_weekday">Normal weekday</option>}{scenarios.map((item) => <option key={item.id ?? item.name} value={item.id ?? item.name}>{item.label ?? item.name ?? item.id}</option>)}</select></label>
      <label>Seed<input type="number" value={seed} onChange={(e) => setSeed(e.target.value)} /></label>
      <strong className="cr-clock">{formatClock(state.time)}</strong>
      <button disabled={!runId} onClick={togglePause}>{state.paused ? 'Resume' : 'Pause'}</button>
      <label>Speed<select value={speed} onChange={(e) => changeSpeed(e.target.value)}>{[1, 5, 15, 60].map((n) => <option key={n} value={n}>{n} sim-min/sec</option>)}</select></label>
      <button className="cr-start" onClick={start}>Start</button>
    </header>
    {error && <p className="cr-error" role="alert">{error}</p>}
    <div className="cr-kpis">{KPI_FIELDS.map(([field, label]) => <article className="cr-kpi" key={field}><small>{label}</small><strong>{state.kpi?.[field] == null || Number.isNaN(state.kpi[field]) ? '–' : field.endsWith('_pct') ? `${state.kpi[field]}%` : state.kpi[field]}</strong></article>)}</div>
    <div className="cr-layout">
      <div className="cr-board-scroll"><div className="cr-board">{columns.map((column) => <UnitColumn key={column.unit} column={column} />)}</div></div>
      <aside className="cr-rail"><h2>Suggestions</h2>{state.pending.length ? state.pending.map((item) => <SuggestionCard key={item.sid} suggestion={item} runId={runId} time={state.time ?? 0} />) : <p className="cr-muted">No pending suggestions</p>}
        <section className="cr-recent"><h2>Recent suggestions</h2>{state.recentSuggestions.slice(-20).reverse().map((item, index) => <div className="cr-recent-item" key={item.sid ?? index}><strong>{item.move?.kind ? item.move.kind.replaceAll('_', ' ') : 'Suggestion'}</strong><span className={item.status === 'expired' ? 'cr-muted' : ''}>{item.status === 'expired' ? 'expired, not applied' : item.status}</span></div>)}</section>
      </aside>
    </div>
  </div>
}
