import { UNIT_LABELS } from '../theme.js'
import { LevelBadge } from './LevelBadge.jsx'

export function MiniFloor({ title, occupancy = {}, queue = [] }) {
  const counts = queue.reduce((result, patient) => { const level = patient.level ?? '—'; result[level] = (result[level] ?? 0) + 1; return result }, {})
  return <section className="mini-floor card"><div className="card-header"><h2>{title}</h2></div><div className="card-body">
    <h3>Unit occupancy</h3><div className="unit-list">{Object.entries(UNIT_LABELS).map(([unit, label]) => {
      const item = occupancy[unit] ?? {}; const used = Number(item.used) || 0; const capacity = Number(item.capacity) || 0; const ratio = capacity ? Math.min(100, used / capacity * 100) : 0
      return <div className="unit-row" key={unit}><div className="unit-heading"><span>{label}</span><strong>{used}/{capacity || '–'}</strong></div><div className="occupancy-track"><span className={capacity && used >= capacity ? 'occupancy-fill full' : 'occupancy-fill'} style={{ width: `${ratio}%` }} /></div></div>
    })}</div><h3>Queue by level</h3><div className="level-counts">{['1', '2', '3A', '3B', '4', '5'].map((level) => <span key={level}><LevelBadge level={level} /> <strong>{counts[level] ?? 0}</strong></span>)}</div></div></section>
}
