export function formatSimTime(value) {
  if (value == null || !Number.isFinite(Number(value))) return '–'
  const minutes = Math.max(0, Math.floor(Number(value)))
  const day = Math.floor(minutes / 1440) + 1
  const withinDay = minutes % 1440
  return `Day ${day} ${String(Math.floor(withinDay / 60)).padStart(2, '0')}:${String(withinDay % 60).padStart(2, '0')}`
}

export function percentChange(fixed, agents) {
  if (fixed == null || agents == null || !Number.isFinite(Number(fixed)) || !Number.isFinite(Number(agents)) || Number(fixed) === 0) return null
  return ((Number(agents) - Number(fixed)) / Number(fixed)) * 100
}

export function mapLogRows(events = []) {
  return events.flatMap((event, index) => {
    const data = event.data ?? {}
    if (!['placement', 'move_applied', 'move_rejected', 'bed_reclaimed', 'safety_reroute'].includes(event.kind)) return []
    const rejected = event.kind === 'move_rejected'
    let agent = 'Guardrail'
    let action = event.kind.replaceAll('_', ' ')
    if (event.kind === 'placement') { agent = 'Patient agent'; action = data.placement ?? 'Placement' }
    if (event.kind === 'move_applied' || rejected) { agent = rejected ? 'Guardrail' : 'Supervisor'; action = data.kind ?? 'Move' }
    return [{ id: `${event.t ?? 't'}-${event.patient_id ?? 'p'}-${index}`, time: event.t, agent, action, reason: data.reason ?? '–', rejected }]
  }).reverse().slice(0, 200)
}
