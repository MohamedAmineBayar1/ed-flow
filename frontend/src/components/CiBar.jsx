import { fmtChange } from '../format.js'

const colors = { good: '#15803d', bad: '#b91c1c', muted: '#94a3b8' }

export function CiBar({ scenarios, metric, lowerIsBetter = true }) {
  const values = scenarios.map((scenario) => {
    const value = scenario.metrics?.[metric]?.rel_change
    const significant = scenario.metrics?.[metric]?.significant === true
    const improvement = value?.mean != null && (lowerIsBetter ? value.mean < 0 : value.mean > 0)
    return { key: scenario.key, title: scenario.title, mean: value?.mean, ci: value?.ci, significant,
      color: !significant ? colors.muted : improvement ? colors.good : colors.bad }
  }).filter((item) => typeof item.mean === 'number' && Number.isFinite(item.mean))

  const width = 760
  const labelWidth = 180
  const plotWidth = 460
  const rightWidth = 120
  const height = Math.max(108, values.length * 34 + 38)
  const rawMin = Math.min(-0.1, ...values.map((item) => item.mean - (item.ci ?? 0)))
  const rawMax = Math.max(0.1, ...values.map((item) => item.mean + (item.ci ?? 0)))
  const padding = (rawMax - rawMin) * 0.08
  const min = rawMin - padding
  const max = rawMax + padding
  const x = (value) => labelWidth + ((value - min) / (max - min)) * plotWidth
  const zero = x(0)

  if (!values.length) return <p style={{ color: 'var(--muted)', margin: 0 }}>No relative change values for this metric.</p>

  return (
    <div style={{ overflowX: 'auto' }}>
      <svg role="img" aria-label="Relative change by scenario with confidence intervals" viewBox={`0 0 ${width} ${height}`} style={{ width: '100%', minWidth: 650, display: 'block' }}>
        <line x1={zero} x2={zero} y1="10" y2={height - 24} stroke="var(--border)" strokeWidth="2" />
        {values.map((item, index) => {
          const y = 24 + index * 34
          const low = x(item.mean - (item.ci ?? 0))
          const high = x(item.mean + (item.ci ?? 0))
          const meanX = x(item.mean)
          return (
            <g key={item.key}>
              <text x={labelWidth - 12} y={y + 4} textAnchor="end" fontSize="12" fill="var(--text)">{item.title}</text>
              <line x1={Math.min(zero, meanX)} x2={Math.max(zero, meanX)} y1={y} y2={y} stroke={item.color} strokeWidth="9" strokeLinecap="round" />
              {item.ci != null && <g stroke={item.color} strokeWidth="2"><line x1={low} x2={high} y1={y} y2={y} /><line x1={low} x2={low} y1={y - 5} y2={y + 5} /><line x1={high} x2={high} y1={y - 5} y2={y + 5} /></g>}
              <circle cx={meanX} cy={y} r="4" fill={item.color} />
              <text x={labelWidth + plotWidth + rightWidth - 4} y={y + 4} textAnchor="end" fontSize="12" fill={item.color}>{fmtChange(item.mean, item.ci)}</text>
            </g>
          )
        })}
        <text x={zero} y={height - 5} textAnchor="middle" fontSize="11" fill="var(--muted)">0%</text>
      </svg>
    </div>
  )
}
