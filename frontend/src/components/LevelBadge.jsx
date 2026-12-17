import { LEVEL_COLORS } from '../theme.js'

// The specified L4 blue and L5 purple are too light for white text at 4.5:1.
const DARK_TEXT_LEVELS = new Set(['2', '3A', '3B', '4', '5'])

export function LevelBadge({ level }) {
  const color = LEVEL_COLORS[level]
  if (!color) return <span className="level-badge">{level ?? '–'}</span>
  return (
    <span className="level-badge" style={{ backgroundColor: color, color: DARK_TEXT_LEVELS.has(level) ? (level === '5' ? '#000000' : '#0f172a') : '#ffffff' }}>
      {level}
    </span>
  )
}
