function display(value, format) {
  if (value == null || Number.isNaN(value)) return '–'
  return format ? format(value) : String(value)
}

export function KpiTile({ label, fixed, agents, format, note }) {
  const change = fixed == null || agents == null || fixed === 0
    ? null
    : ((agents - fixed) / Math.abs(fixed)) * 100

  return (
    <article className="kpi-tile">
      <p className="kpi-label">{label}</p>
      <p className="kpi-values">{display(fixed, format)} <span aria-label="to">→</span> {display(agents, format)}</p>
      <p className="kpi-change">{change == null ? '–' : `${change > 0 ? '+' : ''}${change.toFixed(1)}%`}</p>
      {note && <p className="kpi-note">{note}</p>}
    </article>
  )
}
