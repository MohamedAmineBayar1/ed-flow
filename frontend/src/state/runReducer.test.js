import { describe, expect, it } from 'vitest'
import { initialRunState, runReducer } from './runReducer.js'

const labTick = (t, n = 1) => ({
  type: 'tick', t,
  fixed: { events: Array.from({ length: n }, (_, i) => ({ patient_id: `f${i}` })), kpi: { waiting_count: n }, occupancy: {} },
  agents: { events: Array.from({ length: n }, (_, i) => ({ patient_id: `a${i}` })), kpi: { waiting_count: n + 1 }, occupancy: {} },
})

describe('runReducer', () => {
  it('caps events at 500', () => {
    const state = runReducer(initialRunState(), { type: 'tick', tick: labTick(1, 520) })
    expect(state.events.fixed).toHaveLength(500)
    expect(state.events.agents).toHaveLength(500)
  })

  it('appends series point per tick', () => {
    const once = runReducer(initialRunState(), { type: 'tick', tick: labTick(1) })
    const twice = runReducer(once, { type: 'tick', tick: labTick(2) })
    expect(twice.series).toHaveLength(2)
    expect(twice.series[1]).toEqual({ t: 2, fixedWaiting: 1, agentsWaiting: 2 })
  })

  it('reset clears', () => {
    const populated = runReducer(initialRunState(), { type: 'tick', tick: labTick(1) })
    expect(runReducer(populated, { type: 'reset' })).toEqual(initialRunState())
  })

  it('does not mutate previous state', () => {
    const previous = initialRunState()
    const events = previous.events
    const series = previous.series
    runReducer(previous, { type: 'tick', tick: labTick(1) })
    expect(previous.events).toBe(events)
    expect(previous.series).toBe(series)
    expect(previous.events.fixed).toHaveLength(0)
  })
})
