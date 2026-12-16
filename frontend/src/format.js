const DASH = '–'

function finite(value) {
  return typeof value === 'number' && Number.isFinite(value)
}

export function fmtMin(value) {
  return finite(value) ? `${value.toFixed(1)} min` : DASH
}

export function fmtPct(value) {
  return finite(value) ? `${(value * 100).toFixed(1)}%` : DASH
}

export function fmtChange(mean, ci) {
  if (!finite(mean)) return DASH
  const percent = mean * 100
  const sign = percent < 0 ? '−' : percent > 0 ? '+' : ''
  const change = `${sign}${Math.abs(percent).toFixed(0)}%`
  return finite(ci) ? `${change} ± ${(ci * 100).toFixed(0)}` : change
}
