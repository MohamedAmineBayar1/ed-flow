import { useCallback, useEffect, useReducer, useRef, useState } from 'react'
import { createLab, getBatch, getScenarios, openStream, pause, resume, setSpeed, startBatch } from '../api.js'
import { runReducer, initialRunState } from '../state/runReducer.js'
import { KpiTile } from '../components/KpiTile.jsx'
import { ScenarioPicker } from '../components/ScenarioPicker.jsx'
import { MiniFloor } from '../components/MiniFloor.jsx'
import { WaitingChart } from '../components/WaitingChart.jsx'
import { DecisionLog } from '../components/DecisionLog.jsx'

const metricSpecs = [
  ['door_to_doctor_mean', 'Average wait', (value) => `${value.toFixed(1)} min`, true],
  ['door_to_triage_mean', 'Time to triage', (value) => `${value.toFixed(1)} min`, true],
  ['within_target_critical', '% critical within target', (value) => `${(value * 100).toFixed(1)}%`, false],
]

function safeNumber(value) { return value == null || !Number.isFinite(Number(value)) ? null : Number(value) }
function liveNote(betterWhenLower, fixed, agents) {
  if (fixed == null || agents == null || fixed === 0) return 'Live run comparison'
  const improved = betterWhenLower ? agents < fixed : agents > fixed
  return `${improved ? 'Improved' : 'Changed'} in this run`
}

export default function Lab() {
  const [state, dispatch] = useReducer(runReducer, undefined, initialRunState)
  const [scenarios, setScenarios] = useState([])
  const [scenario, setScenario] = useState('')
  const [seed, setSeed] = useState(1)
  const [speed, setSpeedValue] = useState(60)
  const [runId, setRunId] = useState(null)
  const [error, setError] = useState('')
  const [batch, setBatch] = useState(null)
  const [batching, setBatching] = useState(false)
  const streamRef = useRef(null)
  const runRef = useRef(null)

  useEffect(() => { getScenarios().then((items) => { setScenarios(items); setScenario(items[0]?.key ?? '') }).catch((err) => setError(err.message)); return () => streamRef.current?.close() }, [])

  const startRun = useCallback(async () => {
    streamRef.current?.close(); streamRef.current = null; dispatch({ type: 'reset' }); setBatch(null); setError('')
    try {
      const result = await createLab({ scenario, seed, speed })
      runRef.current = result.run_id; setRunId(result.run_id)
      streamRef.current = openStream(result.run_id, (tick) => dispatch({ type: 'tick', tick }), (code) => { if (code === 4404) setError('Run expired, start a new one') })
    } catch (err) { setError(err.message) }
  }, [scenario, seed, speed])

  const togglePause = useCallback(async () => {
    if (!runId) return
    try { if (state.paused) await resume(runId); else await pause(runId) } catch (err) { setError(err.message) }
  }, [runId, state.paused])

  const changeSpeed = useCallback(async (value) => {
    setSpeedValue(value)
    if (runId && !state.finished) { try { await setSpeed(runId, value) } catch (err) { setError(err.message) } }
  }, [runId, state.finished])

  const runBatch = useCallback(async () => {
    setBatching(true); setBatch(null); setError('')
    try {
      const { job_id: jobId } = await startBatch({ scenario, seeds: 20 })
      let result
      while (true) {
        await new Promise((resolve) => setTimeout(resolve, 2000))
        result = await getBatch(jobId)
        if (result.status !== 'running') break
      }
      if (result.status === 'error') throw new Error(result.error ?? 'Batch failed')
      setBatch(result.result)
    } catch (err) { setError(err.message) } finally { setBatching(false) }
  }, [scenario])

  const aggregate = batch?.metrics
  const live = state.kpi
  const formatMetric = (value, formatter) => { const number = safeNumber(value); return number == null ? '–' : formatter(number) }
  return <div className="lab-layout">
    <ScenarioPicker scenarios={scenarios} selected={scenario} onSelect={setScenario} seed={seed} onSeed={setSeed} speed={speed} onSpeed={changeSpeed} onRun={startRun} onToggle={togglePause} onBatch={runBatch} running={Boolean(runId)} paused={state.paused} finished={state.finished} batching={batching}/>
    <div className="lab-main">
      {error && <div className="lab-alert" role="alert">{error}</div>}
      {state.finished && <div className="finished-banner">Run finished (1 warm-up day + 3 measured days)</div>}
      <section className="kpi-grid">{metricSpecs.map(([key, label, formatter, lower]) => {
        if (aggregate?.[key]) {
          const metric = aggregate[key]; const f = metric.fixed; const a = metric.agents
          const fmt = (side) => `${formatMetric(side?.mean, formatter)} ± ${formatMetric(side?.ci, formatter)}`
          return <KpiTile key={key} label={label} fixed={f?.mean} agents={a?.mean} format={(value) => formatMetric(value, formatter)} note={`20 seeds (tuning)${metric.significant ? '' : ' · not significant'} · fixed ${fmt(f)} → agents ${fmt(a)}`} />
        }
        const fixed = safeNumber(live?.fixed?.[key]); const agents = safeNumber(live?.agents?.[key])
        return <KpiTile key={key} label={label} fixed={fixed} agents={agents} format={(value) => formatMetric(value, formatter)} note={liveNote(lower, fixed, agents)}/>
      })}</section>
      <div className="floor-grid"><MiniFloor title="Fixed rules" occupancy={state.occupancy.fixed} queue={state.queue.fixed}/><MiniFloor title="AI agents" occupancy={state.occupancy.agents} queue={state.queue.agents}/></div>
      <WaitingChart series={state.series}/><DecisionLog events={state.events.agents}/>
    </div>
  </div>
}
