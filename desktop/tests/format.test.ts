import { describe, expect, it } from 'vitest'
import { fmtUptime } from '../src/renderer/format'

describe('fmtUptime', () => {
  it.each([[0, '0s'], [59_000, '59s'], [61_000, '1m 1s'], [3_723_000, '1h 2m 3s'], [90_061_000, '1d 1h 1m']])('%d → %s', (ms, s) => {
    expect(fmtUptime(ms)).toBe(s)
  })
})
