import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { ProcessManager, isAlive, type ProcSpec } from '../src/main/procman'
import { cleanBaseEnv } from '../src/main/env'

let dir: string
let pidFile: string
const managers: ProcessManager[] = []
beforeEach(() => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'fcm-pm-'))
  pidFile = path.join(dir, 'pids.json')
})
afterEach(async () => {
  for (const m of managers.splice(0)) for (const k of m.runningKeys()) await m.stop(k)
})

const pm = () => { const m = new ProcessManager({ pidFile }); managers.push(m); return m }
const spec = (code: string, o: Partial<ProcSpec> = {}): ProcSpec => ({
  key: 'a', command: process.execPath, args: ['-e', code], cwd: dir, env: cleanBaseEnv(process.env),
  logFile: path.join(dir, 'logs', 'a.log'), needsHealth: false, ...o,
})
async function waitFor(fn: () => boolean, ms = 10000) {
  const end = Date.now() + ms
  while (Date.now() < end) { if (fn()) return; await new Promise(r => setTimeout(r, 100)) }
  throw new Error('timeout')
}
const pids = () => JSON.parse(fs.readFileSync(pidFile, 'utf8'))

describe('ProcessManager', () => {
  it('chạy, ghi log ra file, lưu pids.json, stop → stopped', async () => {
    const m = pm()
    m.start(spec("console.log('hello'); console.error('lỗi tiếng Việt'); setInterval(() => {}, 1000)"))
    expect(m.status('a').state).toBe('running')
    const pid = m.status('a').pid!
    expect(pids().a).toMatchObject({ pid, image: 'node.exe' })
    await waitFor(() => { m.pollLogs(); return m.logs('a').includes('lỗi tiếng Việt') })
    expect(m.logs('a')).toContain('hello')
    expect(m.logs('a')[0]).toMatch(/^\[manager \d\d:\d\d:\d\d\] Start: /)
    await m.stop('a')
    expect(m.status('a').state).toBe('stopped')
    expect(isAlive(pid)).toBe(false)
    expect(pids().a).toBeUndefined()
  })
  it('needsHealth → starting', () => {
    const m = pm()
    m.start(spec('setInterval(() => {}, 1000)', { needsHealth: true }))
    expect(m.status('a').state).toBe('starting')
  })
  it('thoát code khác 0 → crashed, giữ dòng log cuối', async () => {
    const m = pm()
    m.start(spec("console.error('boom'); process.exit(3)"))
    await waitFor(() => m.status('a').state === 'crashed')
    const st = m.status('a')
    expect(st.message).toBe('Đã thoát (code=3)')
    expect(st.lastLines).toContain('boom')
    expect(st.pid).toBeUndefined()
  })
  it('thoát code 0 → stopped', async () => {
    const m = pm()
    m.start(spec("console.log('done')"))
    await waitFor(() => m.status('a').state === 'stopped')
  })
  it('lệnh không tồn tại → crashed với thông báo', async () => {
    const m = pm()
    m.start(spec('', { command: path.join(dir, 'khong-co.exe'), args: [] }))
    await waitFor(() => m.status('a').state === 'crashed')
    expect(m.status('a').message).toMatch(/Lỗi khởi động/)
  })
  it('start khi đang chạy → throw', () => {
    const m = pm()
    m.start(spec('setInterval(() => {}, 1000)'))
    expect(() => m.start(spec('setInterval(() => {}, 1000)'))).toThrow('Process đang chạy')
  })
  it('emit status khi đổi, không emit khi patch giống hệt', () => {
    const m = pm()
    const seen: string[] = []
    m.on('status', s => seen.push(s.state))
    m.patch('b', { chromeOpen: true })
    m.patch('b', { chromeOpen: true })
    expect(seen).toEqual(['stopped'])
  })
  it('adopt: PID còn sống + image khớp → external; stop giết được', async () => {
    const m1 = pm()
    m1.start(spec('setInterval(() => {}, 1000)'))
    const pid = m1.status('a').pid!
    const m2 = pm()
    await m2.adopt()
    expect(m2.status('a')).toMatchObject({ state: 'external', pid })
    await m2.stop('a')
    expect(m2.status('a').state).toBe('stopped')
    expect(isAlive(pid)).toBe(false)
    expect(pids().a).toBeUndefined()
  })
  it('adopt: image không khớp (PID bị tái sử dụng) → không nhận, xoá bản ghi', async () => {
    fs.writeFileSync(pidFile, JSON.stringify({ a: { pid: process.pid, image: 'flowcaptcha-backend.exe', startedAt: 1 } }))
    const m = pm()
    await m.adopt()
    expect(m.status('a').state).toBe('stopped')
    expect(pids()).toEqual({})
  })
  it('setExternal: gán khi có PID; xoá khi PID đã chết; bỏ qua khi app đang quản lý', () => {
    const m = pm()
    m.setExternal('x', 999999)
    expect(m.status('x')).toMatchObject({ state: 'external', pid: 999999 })
    m.setExternal('x', undefined)
    expect(m.status('x').state).toBe('stopped')
    m.start(spec('setInterval(() => {}, 1000)'))
    m.setExternal('a', 1234)
    expect(m.status('a').state).toBe('running')
  })
})

describe('ProcessManager — không kill nhầm PID (review I1, M5)', () => {
  const recordPid = (rec: unknown) => fs.writeFileSync(pidFile, JSON.stringify(rec))

  it('stop external: image đã đổi (PID bị tái sử dụng) → không kill, chuyển stopped', async () => {
    let image = 'node.exe'
    const killed: number[] = []
    const m = new ProcessManager({ pidFile, kill: async pid => { killed.push(pid) }, nameOf: async () => image })
    recordPid({ a: { pid: process.pid, image: 'node.exe', startedAt: 1 } })
    await m.adopt()
    expect(m.status('a').state).toBe('external')
    image = 'chrome.exe'
    await m.stop('a')
    expect(killed).toEqual([])
    expect(m.status('a').state).toBe('stopped')
    expect(pids()).toEqual({})
  })
  it('stop external: stillOwner trả false → không kill', async () => {
    const killed: number[] = []
    const m = new ProcessManager({ pidFile, kill: async pid => { killed.push(pid) } })
    m.setExternal('x', process.pid)
    await m.stop('x', async () => false)
    expect(killed).toEqual([])
    expect(m.status('x').state).toBe('stopped')
  })
  it('stop external: còn đúng chủ → kill', async () => {
    const killed: number[] = []
    let alive = true
    const m = new ProcessManager({ pidFile, kill: async pid => { killed.push(pid); alive = false }, isAlive: () => alive })
    m.setExternal('x', 4242)
    await m.stop('x', async pid => pid === 4242)
    expect(killed).toEqual([4242])
  })
  it('reconcile: PID chết hoặc image đổi → stopped; còn khớp → giữ external', async () => {
    let image = 'cloudflared.exe'
    const m = new ProcessManager({ pidFile, nameOf: async () => image })
    recordPid({ tunnel: { pid: process.pid, image: 'cloudflared.exe', startedAt: 1 }, dead: { pid: 999999, image: 'x.exe', startedAt: 1 } })
    await m.adopt()
    m.setExternal('dead2', 999999)
    await m.reconcile('dead2')
    expect(m.status('dead2').state).toBe('stopped')
    await m.reconcile('tunnel')
    expect(m.status('tunnel').state).toBe('external')
    image = 'other.exe'
    await m.reconcile('tunnel')
    expect(m.status('tunnel').state).toBe('stopped')
  })
  it('external lấy từ port (không có image): port hết nghe → stopped dù PID còn sống', () => {
    const m = pm()
    m.setExternal('x', process.pid)
    m.setExternal('x', undefined)
    expect(m.status('x').state).toBe('stopped')
  })
  it('pids.json sai cấu trúc → adopt không throw, bỏ bản ghi hỏng', async () => {
    recordPid({ a: null, b: { pid: 'x' }, c: { pid: process.pid }, d: [1] })
    const m = new ProcessManager({ pidFile, nameOf: async () => null })
    await expect(m.adopt()).resolves.toBeUndefined()
    for (const k of ['a', 'b', 'c', 'd']) expect(m.status(k).state).toBe('stopped')
    expect(pids()).toEqual({})
  })
})
