import { BOARD_COLUMNS, UNIT_LABELS } from './theme.js'

const severity = { '1': 0, '2': 1, '3A': 2, '3B': 3, '4': 4, '5': 5 }

export function formatClock(t) {
  if (t == null || !Number.isFinite(Number(t))) return 'Day – --:--'
  const minutes = Math.max(0, Math.floor(Number(t)))
  const day = Math.floor(minutes / 1440) + 1
  const hour = Math.floor((minutes % 1440) / 60)
  const minute = minutes % 60
  return `Day ${day} ${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}`
}

export function expiresIn(created_t, t, expiry = 10) {
  return Math.max(0, Math.ceil(Number(created_t) + expiry - Number(t)))
}

export function sortPatients(items = []) {
  return [...items].sort((a, b) => (severity[a.level] ?? 99) - (severity[b.level] ?? 99) || (Number(b.waited) || 0) - (Number(a.waited) || 0))
}

export function columnItems(queue = [], occupancy = {}) {
  const byUnit = Object.fromEntries(BOARD_COLUMNS.map((unit) => [unit, []]))
  for (const patient of queue) {
    const target = ['doctor', 'bed', 'fast_track'].includes(patient.stage) ? 'WAITING' : patient.stage === 'triage' ? 'TRIAGE' : null
    if (target) byUnit[target].push(patient)
  }
  return BOARD_COLUMNS.map((unit) => ({
    unit,
    label: unit === 'WAITING' ? 'Waiting' : (UNIT_LABELS[unit] ?? unit),
    patients: sortPatients(byUnit[unit]),
    used: unit === 'WAITING' ? byUnit.WAITING.length : Number(occupancy[unit]?.used ?? 0),
    capacity: occupancy[unit]?.capacity ?? null,
  }))
}

export function moveTitle(kind = '') {
  const known = {
    open_triage_post: 'Open extra triage post', close_triage_post: 'Close extra triage post',
    team_triage_on: 'Start team triage', team_triage_off: 'Stop team triage',
    to_fast_track: 'Move to fast track', move_boarders: 'Move boarders to ward overflow',
    lend_bed: 'Lend bed', return_bed: 'Return bed',
  }
  if (known[kind]) return known[kind]
  return String(kind).replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase())
}
