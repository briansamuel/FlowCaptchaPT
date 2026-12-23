import type { Result } from '../shared/types'

/** Bọc handler trả Result: exception (EPERM, ổ đĩa không có...) → { ok: false, errors } để UI báo lỗi. */
export function safeResult<A extends unknown[], R>(fn: (...args: A) => R | Promise<R>): (...args: A) => Promise<R | Result<never>> {
  return async (...args: A) => {
    try {
      return await fn(...args)
    } catch (e) {
      return { ok: false, errors: [e instanceof Error ? e.message : String(e)] }
    }
  }
}
