import { describe, expect, it } from 'vitest'
import { safeResult } from '../src/main/safe'

describe('safeResult', () => {
  it('trả nguyên kết quả khi không lỗi', async () => {
    expect(await safeResult(async (a: number) => ({ ok: true, value: a + 1 }))(1)).toEqual({ ok: true, value: 2 })
  })
  it('exception (sync hoặc async) → { ok: false, errors: [message] } thay vì reject im lặng', async () => {
    expect(await safeResult(() => { throw new Error('EPERM: operation not permitted') })()).toEqual({ ok: false, errors: ['EPERM: operation not permitted'] })
    expect(await safeResult(async () => { throw new Error('boom') })()).toEqual({ ok: false, errors: ['boom'] })
  })
})
