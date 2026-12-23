export interface HttpResult {
  ok: boolean
  status: number
  body: unknown
  error?: string
}

export async function getJson(url: string, timeoutMs: number): Promise<HttpResult> {
  const ac = new AbortController()
  const timer = setTimeout(() => ac.abort(), timeoutMs)
  try {
    const r = await fetch(url, { signal: ac.signal })
    const text = await r.text()
    let body: unknown = text
    try { body = JSON.parse(text) } catch { /* giữ text */ }
    return { ok: r.ok, status: r.status, body }
  } catch (e) {
    const err = e as Error
    return { ok: false, status: 0, body: null, error: err.name === 'AbortError' ? 'timeout' : err.message }
  } finally {
    clearTimeout(timer)
  }
}
