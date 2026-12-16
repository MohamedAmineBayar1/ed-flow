export const initialRunState = () => ({
  events: { fixed: [], agents: [] },
  kpi: null,
  occupancy: {},
  queue: [],
  pending: [],
  recentSuggestions: [],
  series: [],
  paused: false,
  finished: false,
  time: null,
})

export function runReducer(state, action) {
  if (action.type === 'reset') return initialRunState()
  if (action.type !== 'tick') return state

  const tick = action.tick ?? action.payload ?? action
  const next = { ...state, paused: Boolean(tick.paused), finished: Boolean(tick.finished), time: tick.t ?? null }

  if (tick.fixed && tick.agents) {
    next.events = {
      fixed: [...state.events.fixed, ...(tick.fixed.events ?? [])].slice(-500),
      agents: [...state.events.agents, ...(tick.agents.events ?? [])].slice(-500),
    }
    next.kpi = { fixed: tick.fixed.kpi ?? null, agents: tick.agents.kpi ?? null }
    next.occupancy = { fixed: tick.fixed.occupancy ?? {}, agents: tick.agents.occupancy ?? {} }
    next.queue = { fixed: tick.fixed.queue ?? [], agents: tick.agents.queue ?? [] }
    next.series = [...state.series, {
      t: tick.t,
      fixedWaiting: tick.fixed.kpi?.waiting_count ?? null,
      agentsWaiting: tick.agents.kpi?.waiting_count ?? null,
    }].slice(-720)
    next.pending = []
    next.recentSuggestions = []
  } else {
    next.events = { ...state.events, control: [...(state.events.control ?? []), ...(tick.events ?? [])].slice(-500) }
    next.kpi = tick.kpi ?? null
    next.occupancy = tick.occupancy ?? {}
    next.queue = tick.queue ?? []
    next.pending = tick.pending ?? []
    next.recentSuggestions = tick.recent_suggestions ?? []
    next.series = [...state.series, { t: tick.t, waiting: tick.kpi?.waiting_count ?? null }].slice(-720)
  }
  return next
}
