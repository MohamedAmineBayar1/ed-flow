import { describe, expect, it } from 'vitest'
import { fmtChange, fmtMin, fmtPct } from './format.js'

describe('benchmark formatters', () => {
  it('formats minutes and percentages', () => {
    expect(fmtMin(23.4)).toBe('23.4 min')
    expect(fmtPct(0.973)).toBe('97.3%')
  })

  it('formats relative change with a real minus sign and CI', () => {
    expect(fmtChange(-0.18, 0.04)).toBe('−18% ± 4')
  })

  it('handles undefined, positive values, absent intervals, and NaN', () => {
    expect(fmtMin(undefined)).toBe('–')
    expect(fmtPct(undefined)).toBe('–')
    expect(fmtChange(0.2, 0.05)).toBe('+20% ± 5')
    expect(fmtChange(0.2, null)).toBe('+20%')
    expect(fmtChange(Number.NaN, 0.1)).toBe('–')
    expect(fmtMin(Number.NaN)).toBe('–')
  })
})
