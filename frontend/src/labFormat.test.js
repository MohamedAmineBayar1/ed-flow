import { describe, expect, it } from 'vitest'
import { formatSimTime, mapLogRows, percentChange } from './labFormat.js'

describe('lab formatting helpers', () => {
  it('formats simulation minutes as day and time', () => {
    expect(formatSimTime(0)).toBe('Day 1 00:00')
    expect(formatSimTime(1505)).toBe('Day 2 01:05')
  })

  it('calculates a null-safe percent change', () => {
    expect(percentChange(20, 15)).toBe(-25)
    expect(percentChange(null, 15)).toBeNull()
    expect(percentChange(0, 15)).toBeNull()
  })

  it('maps rejected moves to red rejected rows with their reason', () => {
    expect(mapLogRows([{ t: 12, kind: 'move_rejected', data: { kind: 'surge', reason: 'Capacity limit' } }])).toEqual([
      expect.objectContaining({ time: 12, agent: 'Guardrail', action: 'surge', reason: 'Capacity limit', rejected: true }),
    ])
  })
})
