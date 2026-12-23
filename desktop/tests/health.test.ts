import { afterAll, beforeAll, describe, expect, it } from 'vitest'
import http from 'node:http'
import type { AddressInfo } from 'node:net'
import { getJson } from '../src/main/health'

let srv: http.Server
let base: string
beforeAll(async () => {
  srv = http.createServer((req, res) => {
    if (req.url === '/ok') return res.end('{"status":"ok"}')
    if (req.url === '/text') return res.end('hello')
    if (req.url === '/500') { res.statusCode = 500; return res.end('{"e":1}') }
    // /slow: không trả lời
  })
  await new Promise<void>(r => srv.listen(0, '127.0.0.1', () => r()))
  base = `http://127.0.0.1:${(srv.address() as AddressInfo).port}`
})
afterAll(() => { srv.closeAllConnections(); srv.close() })

describe('getJson', () => {
  it('200 JSON', async () => expect(await getJson(`${base}/ok`, 2000)).toEqual({ ok: true, status: 200, body: { status: 'ok' } }))
  it('không phải JSON → body là text', async () => expect((await getJson(`${base}/text`, 2000)).body).toBe('hello'))
  it('500 → ok false', async () => expect(await getJson(`${base}/500`, 2000)).toMatchObject({ ok: false, status: 500 }))
  it('timeout', async () => expect(await getJson(`${base}/slow`, 300)).toMatchObject({ ok: false, status: 0, error: 'timeout' }))
  it('không kết nối được', async () => expect((await getJson('http://127.0.0.1:1/x', 2000)).ok).toBe(false))
})
