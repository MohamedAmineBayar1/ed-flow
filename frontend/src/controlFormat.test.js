import { describe, expect, it } from 'vitest'
import { columnItems, expiresIn, formatClock, moveTitle, sortPatients } from './controlFormat.js'

describe('Control Room formatting', () => {
  it('formats simulation clock and expiry countdown', () => {
    expect(formatClock(0)).toBe('Day 1 00:00')
    expect(formatClock(1501)).toBe('Day 2 01:01')
    expect(expiresIn(4, 5)).toBe(9)
    expect(expiresIn(4, 14)).toBe(0)
  })
  it('sorts clinical severity then longest wait', () => {
    expect(sortPatients([{ level: '3A', waited: 40 }, { level: '1', waited: 3 }, { level: '3A', waited: 80 }]).map((p) => p.waited)).toEqual([3, 80, 40])
  })
  it('maps queue patients and occupancy into board columns', () => {
    const columns = columnItems([{ id: 1, stage: 'doctor' }, { id: 2, stage: 'triage' }], { TRIAGE: { used: 1, capacity: 4 } })
    expect(columns.map((c) => c.unit)).toEqual(['WAITING', 'TRIAGE', 'SAUV', 'BOX', 'FAST_TRACK', 'OBS', 'UHCD', 'USR'])
    expect(columns[0].patients[0].id).toBe(1)
    expect(columns[1].used).toBe(1)
  })
  it('makes known move names readable', () => {
    expect(moveTitle('open_triage_post')).toBe('Open extra triage post')
    expect(moveTitle('team_triage_off')).toBe('Stop team triage')
    expect(moveTitle('move_boarders')).toBe('Move boarders to ward overflow')
  })
  it('falls back to title case for unknown kinds', () => expect(moveTitle('some_new_move')).toBe('Some New Move'))
})
