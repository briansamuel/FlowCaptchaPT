import { afterEach, describe, expect, it } from 'vitest'
import fs from 'node:fs'
import net from 'node:net'
import os from 'node:os'
import path from 'node:path'
import { Manager, type ManagerDeps } from '../src/main/manager'
import { ProcessManager, type PmOptions } from '../src/main/procman'
import { Store } from '../src/main/store'
import { getJson } from '../src/main/health'
import { instKey, type Instance } from '../src/shared/types'

const FAKE = path.join(__dirname, 'fixtures', 'fake-backend.cjs')
const live: Manager[] = []
afterEach(async () => { for (const m of live.splice(0)) { await m.stopAll(); m.dispose() } })

function freePort(): Promise<number> {
  return new Promise((res, rej) => {
    const s = net.createServer()
    s.listen(0, '127.0.0.1', () => { const p = (s.address() as net.AddressInfo).port; s.close(() => res(p)) })
    s.on('error', rej)
  })
}
async function waitFor(fn: () => boolean | Promise<boolean>, ms = 15000) {
  const end = Date.now() + ms
  while (Date.now() < end) { if (await fn()) return; await new Promise(r => setTimeout(r, 100)) }
  throw new Error('timeout')
}

function setup(over: Partial<ManagerDeps> = {}, pmOpts: PmOptions = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'fcm-mgr-'))
  const pm = new ProcessManager({ pidFile: path.join(dir, 'config', 'pids.json'), ...pmOpts })
  const launched: { command: string; args: string[] }[] = []
  const deps: ManagerDeps = {
    store: new Store(path.join(dir, 'config')), pm,
    backend: { command: process.execPath, prefixArgs: [FAKE] },
    version: 'test', env: { ...process.env }, defaultDataDir: path.join(dir, 'data'),
    exists: fs.existsSync, listening: async () => new Map(), fetchJson: getJson,
    launch: (command, args) => launched.push({ command, args }),
    ensureDir: p => fs.mkdirSync(p, { recursive: true }), writeFile: (p, s) => fs.writeFileSync(p, s),
    sleep: async () => {}, ...over,
  }
  const m = new Manager(deps)
  live.push(m)
  const dataDir = path.join(dir, 'data')
  expect(m.saveSettings({ ...m.settings, dataDir, browserPath: process.execPath }).ok).toBe(true)
  return { m, pm, dataDir, launched }
}

async function addInstance(m: Manager, o: Partial<Instance> = {}) {
  // OS có thể trả lại đúng port đã được gán (chưa bind) làm CDP của instance trước → bỏ qua
  const used = new Set(m.instances.flatMap(i => [i.port, i.cdpPort, i.port + 1]))
  let port = await freePort()
  while (used.has(port) || used.has(port + 1)) port = await freePort()
  const inst: Instance = { ...m.suggest(), port, cdpPort: port + 1, ...o }
  expect(m.saveInstance(inst, null)).toEqual({ ok: true })
  return inst
}

describe('Manager — cấu hình', () => {
  it('cần setup khi chưa có dataDir', () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'fcm-mgr-'))
    const m = new Manager({ store: new Store(dir), pm: new ProcessManager(), backend: { command: 'x', prefixArgs: [] }, version: 't', env: {}, defaultDataDir: 'D:\\d', exists: () => false, listening: async () => new Map(), fetchJson: getJson, launch: () => {}, ensureDir: () => {}, writeFile: () => {}, sleep: async () => {} })
    expect(m.state()).toMatchObject({ needsSetup: true, defaultDataDir: 'D:\\d', instances: [] })
  })
  it('thêm instance trùng ID → lỗi; sửa giữ nguyên ID → ok', async () => {
    const { m } = setup()
    const a = await addInstance(m)
    expect(m.saveInstance({ ...a, port: a.port + 10 }, null).errors?.join()).toMatch(/đã tồn tại/)
    expect(m.saveInstance({ ...a, name: 'Đổi tên' }, a.id)).toEqual({ ok: true })
    expect(m.instances[0].name).toBe('Đổi tên')
  })
  it('xoá instance', async () => {
    const { m } = setup()
    const a = await addInstance(m)
    expect(m.deleteInstance(a.id)).toEqual({ ok: true })
    expect(m.instances).toEqual([])
  })
})

describe('Manager — vòng đời instance', () => {
  it('start → running qua /api/health → ready → khoá sửa port → stop', async () => {
    const { m, pm, dataDir } = setup()
    const a = await addInstance(m)
    const key = instKey(a.id)
    expect(await m.startInstance(a.id)).toEqual({ ok: true })
    expect(pm.status(key).state).toBe('starting')
    await waitFor(async () => { await m.poll(); return pm.status(key).state === 'running' })

    const ready = await m.checkReady(a.id)
    expect(ready.value).toMatchObject({ ready: true })

    expect(m.saveInstance({ ...a, port: a.port + 100 }, a.id).errors).toEqual(['Dừng instance trước khi đổi ID, port, CDP port, profile hoặc DB'])
    expect(m.saveInstance({ ...a, name: 'ok khi chạy' }, a.id).ok).toBe(true)
    expect(m.deleteInstance(a.id).ok).toBe(false)

    await waitFor(() => { pm.pollLogs(); return m.logs(key).some(l => l.startsWith(`fake instance port=${a.port} base=${dataDir}`)) })
    expect(fs.existsSync(path.join(dataDir, 'logs', `inst-${a.id}.log`))).toBe(true)

    expect(await m.stopInstance(a.id)).toEqual({ ok: true })
    expect(pm.status(key).state).toBe('stopped')
  })
  it('backend thoát ngay → crashed với log cuối', async () => {
    const { m, pm } = setup({ env: { ...process.env, FAKE_CRASH: '1' } })
    const a = await addInstance(m)
    await m.startInstance(a.id)
    await waitFor(() => pm.status(instKey(a.id)).state === 'crashed')
    expect(pm.status(instKey(a.id)).lastLines).toContain('boom')
  })
  it('port đang bị process khác chiếm → lỗi + external', async () => {
    const { m, pm } = setup({ listening: async () => new Map([[0, 0]]) })
    const a = await addInstance(m)
    ;(m as unknown as { d: ManagerDeps }).d.listening = async () => new Map([[a.port, 4242]])
    const r = await m.startInstance(a.id)
    expect(r.errors).toEqual([`Port ${a.port} đang bị process PID 4242 chiếm`])
    expect(pm.status(instKey(a.id))).toMatchObject({ state: 'external', pid: 4242 })
  })
  it('thiếu backend exe → lỗi rõ, không đổi trạng thái', async () => {
    const { m, pm } = setup({ backend: { command: 'C:\\khong-co\\flowcaptcha-backend.exe', prefixArgs: [] } })
    const a = await addInstance(m)
    expect((await m.startInstance(a.id)).errors).toEqual(['Không tìm thấy backend: C:\\khong-co\\flowcaptcha-backend.exe'])
    expect(pm.status(instKey(a.id)).state).toBe('stopped')
  })
  it('poll đánh dấu external khi port có process nghe, và chromeOpen theo CDP port', async () => {
    const { m, pm } = setup()
    const a = await addInstance(m)
    ;(m as unknown as { d: ManagerDeps }).d.listening = async () => new Map([[a.port, 999999], [a.cdpPort, 1]])
    await m.poll()
    expect(pm.status(instKey(a.id))).toMatchObject({ state: 'external', pid: 999999, chromeOpen: true })
  })
})

describe('Manager — Chrome, tunnel, mint', () => {
  it('openChrome: gọi launch với đúng tham số; CDP đang mở → lỗi', async () => {
    const { m, launched, dataDir } = setup()
    const a = await addInstance(m)
    expect(await m.openChrome(a.id, true)).toEqual({ ok: true })
    expect(launched[0].command).toBe(process.execPath)
    expect(launched[0].args).toContain(`--user-data-dir=${path.win32.join(dataDir, a.profileDir)}`)
    expect(launched[0].args[launched[0].args.length - 1]).toBe('https://flow.google.com/')
    ;(m as unknown as { d: ManagerDeps }).d.listening = async () => new Map([[a.cdpPort, 1]])
    expect((await m.openChrome(a.id, false)).errors?.[0]).toMatch(/đang mở/)
  })
  it('openChrome + proxy: instance chạy → qua relay; chưa chạy → tĩnh đi thẳng, xoay báo lỗi', async () => {
    const { m, launched } = setup()
    const deps = (m as unknown as { d: ManagerDeps }).d
    const flag = () => launched[launched.length - 1].args.find(a => a.startsWith('--proxy-server='))
    const st = await addInstance(m, { cdpPort: 30001, proxy: { mode: 'static', server: '1.2.3.4:1080', apiUrl: '', type: 'socks5' } })
    expect(await m.openChrome(st.id, true)).toEqual({ ok: true })
    expect(flag()).toBe('--proxy-server=socks5://1.2.3.4:1080')
    deps.listening = async () => new Map([[40001, 77]])            // relay của instance đang nghe
    expect(await m.openChrome(st.id, true)).toEqual({ ok: true })
    expect(flag()).toBe('--proxy-server=socks5://127.0.0.1:40001')

    deps.listening = async () => new Map()
    const api = await addInstance(m, { cdpPort: 30101, proxy: { mode: 'api', server: '', apiUrl: 'https://proxyxoay.shop/api/get.php?key=k', type: 'http' } })
    const n = launched.length
    expect((await m.openChrome(api.id, true)).errors?.[0]).toMatch(/Start instance trước/)
    expect(launched.length).toBe(n)                                // không mở Chrome bằng IP thật
    deps.listening = async () => new Map([[40101, 77]])
    expect(await m.openChrome(api.id, true)).toEqual({ ok: true })
    expect(flag()).toBe('--proxy-server=http://127.0.0.1:40101')

    const none = await addInstance(m)
    expect(await m.openChrome(none.id, true)).toEqual({ ok: true })
    expect(flag()).toBeUndefined()
  })
  it('openChrome + proxy có user:pass: chỉ qua relay, chưa chạy thì báo lỗi', async () => {
    const { m, launched } = setup()
    const deps = (m as unknown as { d: ManagerDeps }).d
    const a = await addInstance(m, { cdpPort: 30301, proxy: { mode: 'static', server: '203.0.113.5:22673:user1:s3cret', apiUrl: '', type: 'http' } })
    const n = launched.length
    expect((await m.openChrome(a.id, true)).errors?.[0]).toMatch(/user:pass chỉ dùng được qua relay/)
    expect(launched.length).toBe(n)                                // không mở Chrome nối thẳng (sẽ hỏi mật khẩu)
    deps.listening = async () => new Map([[40301, 77]])
    expect(await m.openChrome(a.id, true)).toEqual({ ok: true })
    const flag = launched[launched.length - 1].args.find(x => x.startsWith('--proxy-server='))
    expect(flag).toBe('--proxy-server=http://127.0.0.1:40301')
    expect(launched[launched.length - 1].args.join(' ')).not.toContain('s3cret')
  })
  it('startInstance: port relay proxy bị chiếm → lỗi, không spawn', async () => {
    const { m, pm } = setup()
    const a = await addInstance(m, { cdpPort: 30201, proxy: { mode: 'static', server: '1.2.3.4:8080', apiUrl: '', type: 'http' } })
    ;(m as unknown as { d: ManagerDeps }).d.listening = async () => new Map([[40201, 4321]])
    expect((await m.startInstance(a.id)).errors).toEqual(['Port relay proxy 40201 đang bị process PID 4321 chiếm'])
    expect(pm.status(instKey(a.id)).state).toBe('stopped')
  })
  it('openChrome: không tìm thấy Chrome → lỗi', async () => {
    const { m } = setup()
    const a = await addInstance(m)
    m.saveSettings({ ...m.settings, browserPath: 'C:\\khong-co\\chrome.exe' })
    expect((await m.openChrome(a.id, false)).errors?.[0]).toMatch(/Không tìm thấy Chrome/)
  })
  it('tunnel: thiếu hostname → lỗi; đủ → ghi cloudflared.yml', async () => {
    const { m, dataDir } = setup()
    const a = await addInstance(m)
    m.saveSettings({ ...m.settings, cloudflaredPath: process.execPath, tunnel: { enabled: true, tunnelId: 'tid', credentialsFile: 'C:\\c.json', protocol: 'http2' } })
    expect((await m.startTunnel()).errors).toEqual(['Chưa có instance nào có hostname'])
    m.saveInstance({ ...a, hostname: 'x.example.com' }, a.id)
    expect(m.previewTunnel().value).toContain(`service: http://localhost:${a.port}`)
    expect(await m.startTunnel()).toEqual({ ok: true })
    expect(fs.readFileSync(path.join(dataDir, 'cloudflared.yml'), 'utf8')).toContain('hostname: x.example.com')
  })
  it('thiết lập tunnel: login → create (điền cấu hình) → route dns, không ghi đè DNS', async () => {
    const home = fs.mkdtempSync(path.join(os.tmpdir(), 'fcm-home-'))
    const cert = path.join(home, '.cloudflared', 'cert.pem')
    const calls: string[][] = []
    const run: ManagerDeps['run'] = async (_cmd, args) => {
      calls.push(args)
      if (args[1] === 'login') {
        fs.mkdirSync(path.dirname(cert), { recursive: true }); fs.writeFileSync(cert, 'x')
        return { code: 0, output: 'You have successfully logged in.', timedOut: false }
      }
      if (args[1] === 'create') {
        return { code: 0, timedOut: false, output: `Tunnel credentials written to ${home}\\.cloudflared\\11111111-2222-3333-4444-555555555555.json. Keep this file secret.\n\nCreated tunnel ${args[2]} with id 11111111-2222-3333-4444-555555555555` }
      }
      const host = args[4]
      if (host === 'taken.example.com') return { code: 1, timedOut: false, output: 'Failed to add route: code: 1003, reason: An A, AAAA, or CNAME record with that host already exists.' }
      return { code: 0, timedOut: false, output: `INF Added CNAME ${host} which will route to this tunnel` }
    }
    const { m } = setup({ run, env: { ...process.env, USERPROFILE: home, TUNNEL_ORIGIN_CERT: '' } })
    m.saveSettings({ ...m.settings, cloudflaredPath: process.execPath })

    expect(m.state().detected.cloudflaredLoggedIn).toBe(false)
    expect((await m.tunnelCreate('may-2')).errors?.[0]).toMatch(/Chưa đăng nhập/)
    expect((await m.tunnelLogin()).ok).toBe(true)
    expect(m.state().detected.cloudflaredLoggedIn).toBe(true)
    expect((await m.tunnelLogin()).value).toMatch(/Đã đăng nhập/)          // có cert → không chạy login lần 2
    expect(calls.filter(c => c[1] === 'login')).toHaveLength(1)

    expect((await m.tunnelCreate('tên sai')).errors?.[0]).toMatch(/Tên tunnel/)
    const created = await m.tunnelCreate('may-2')
    expect(created.value?.tunnelId).toBe('11111111-2222-3333-4444-555555555555')
    expect(m.settings.tunnel.tunnelId).toBe('11111111-2222-3333-4444-555555555555')
    expect(m.settings.tunnel.credentialsFile).toMatch(/11111111-2222-3333-4444-555555555555\.json$/)

    const a = await addInstance(m, { hostname: 'captcha13.example.com' })
    await addInstance(m, { hostname: 'taken.example.com', id: '99', profileDir: 'p99', dbPath: 'd99.db' })
    const dns = await m.tunnelRouteDns()
    expect(dns.value).toEqual([
      { hostname: a.hostname, status: 'added', message: 'Đã tạo CNAME trỏ về tunnel này' },
      expect.objectContaining({ hostname: 'taken.example.com', status: 'conflict' }),
    ])
    const route = calls.filter(c => c[1] === 'route')
    expect(route[0]).toEqual(['tunnel', 'route', 'dns', '11111111-2222-3333-4444-555555555555', 'captcha13.example.com'])
    expect(route.flat()).not.toContain('--overwrite-dns')
  })
  it('mint: start → running qua /health; mintLogin bị chặn khi mint chạy', async () => {
    const { m, pm } = setup()
    const port = await freePort()
    expect(m.saveSettings({ ...m.settings, mint: { ...m.settings.mint, port } }).ok).toBe(true)
    expect(await m.startMint()).toEqual({ ok: true })
    await waitFor(async () => { await m.poll(); return pm.status('mint').state === 'running' })
    expect((await m.mintLogin(1)).errors).toEqual(['Dừng mint-service trước khi đăng nhập slot'])
    await m.stopMint()
    expect((await m.mintLogin(9)).errors).toEqual(['Slot phải từ 1 đến 2'])
  })
  it('đổi dataDir khi còn process chạy → lỗi', async () => {
    const { m } = setup()
    const a = await addInstance(m)
    await m.startInstance(a.id)
    expect(m.saveSettings({ ...m.settings, dataDir: 'D:\\khac' }).errors).toEqual(['Dừng tất cả process trước khi đổi thư mục dữ liệu'])
  })
  it('startAll chỉ chạy instance autoStart, gom lỗi', async () => {
    const { m, pm } = setup()
    const a = await addInstance(m)
    const b = await addInstance(m, { id: '02', name: 'B', profileDir: 'p2', dbPath: 'd2.db', autoStart: false })
    expect(await m.startAll()).toEqual({ ok: true })
    expect(pm.status(instKey(a.id)).state).toBe('starting')
    expect(pm.status(instKey(b.id)).state).toBe('stopped')
    await m.stopAll()
    expect(pm.status(instKey(a.id)).state).toBe('stopped')
  })
})

describe('Manager — review fixes (I1, I3)', () => {
  const deps = (m: Manager) => (m as unknown as { d: ManagerDeps }).d

  it('stop instance external: port không còn thuộc PID đó → không kill', async () => {
    const killed: number[] = []
    const { m, pm } = setup({}, { kill: async pid => { killed.push(pid) }, isAlive: () => true })
    const a = await addInstance(m)
    deps(m).listening = async () => new Map([[a.port, 4242]])
    await m.poll()
    expect(pm.status(instKey(a.id))).toMatchObject({ state: 'external', pid: 4242 })
    deps(m).listening = async () => new Map([[a.port, 5555]])
    await m.stopInstance(a.id)
    expect(killed).toEqual([])
    expect(pm.status(instKey(a.id)).state).toBe('stopped')
  })
  it('stop instance external: vẫn đúng PID nghe port → kill', async () => {
    const killed: number[] = []
    let alive = true
    const { m } = setup({}, { kill: async pid => { killed.push(pid); alive = false }, isAlive: () => alive })
    const a = await addInstance(m)
    deps(m).listening = async () => new Map([[a.port, 4242]])
    await m.poll()
    await m.stopInstance(a.id)
    expect(killed).toEqual([4242])
  })
  it('poll đồng bộ lại tunnel external đã chết', async () => {
    const { m, pm } = setup()
    pm.setExternal('tunnel', 999999)
    await m.poll()
    expect(pm.status('tunnel').state).toBe('stopped')
  })
  it('saveSettings: không tạo được thư mục dữ liệu → lỗi rõ', () => {
    const { m } = setup()
    deps(m).ensureDir = () => { throw new Error("ENOENT: no such file or directory, mkdir 'Q:/x'") }
    expect(m.saveSettings({ ...m.settings, dataDir: 'Q:/x' }).errors?.[0]).toMatch(/^Không tạo được thư mục dữ liệu: ENOENT/)
  })
  it('startInstance: lỗi ghi đĩa → trả lỗi thay vì throw', async () => {
    const { m } = setup()
    const a = await addInstance(m)
    deps(m).ensureDir = () => { throw new Error('EPERM: operation not permitted') }
    expect((await m.startInstance(a.id)).errors).toEqual(['EPERM: operation not permitted'])
  })
})
