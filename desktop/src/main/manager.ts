import { EventEmitter } from 'node:events'
import path from 'node:path'
import type { AppState, Instance, Result, RouteResult, Settings } from '../shared/types'
import { instKey } from '../shared/types'
import { suggestInstance } from './allocate'
import { chromeArgs } from './chrome'
import { browserCandidates, cloudflaredCandidates, resolveTool } from './detect'
import { buildInstanceEnv, buildMintEnv, cleanBaseEnv } from './env'
import type { HttpResult } from './health'
import type { BackendCmd } from './paths'
import type { ProcessManager } from './procman'
import type { Store } from './store'
import { runCommand, type RunFn } from './cli'
import { buildTunnelYaml } from './tunnelYaml'
import { certPath, classifyRoute, defaultTunnelName, lastError, parseCreate, parseLoginUrl, TUNNEL_NAME_RE } from './tunnelSetup'
import { mintPorts, mintSlotCount, validateInstance, validateProxy, validateSettings, validateTunnel } from './validate'
import { parseProxyServer, proxyEnabled, proxyHasAuth, relayPort, relayProxyServer } from '../shared/proxy'

export interface ManagerDeps {
  store: Store
  pm: ProcessManager
  backend: BackendCmd
  version: string
  env: NodeJS.ProcessEnv
  defaultDataDir: string
  exists(p: string): boolean
  listening(): Promise<Map<number, number>>
  fetchJson(url: string, timeoutMs: number): Promise<HttpResult>
  launch(command: string, args: string[]): void
  ensureDir(p: string): void
  writeFile(p: string, data: string): void
  sleep(ms: number): Promise<void>
  /** cloudflared.exe đóng gói kèm app (resources/cloudflared) — dùng khi máy không cài sẵn. */
  bundledCloudflared?: string
  /** Chạy lệnh tới khi thoát (thiết lập tunnel); mặc định runCommand. */
  run?: RunFn
}

const OK: Result = { ok: true }
const fail = (...errors: string[]): Result<never> => ({ ok: false, errors })
const LOCKED: (keyof Instance)[] = ['id', 'port', 'cdpPort', 'profileDir', 'dbPath']
const STARTING_TIMEOUT_MS = 60_000

export class Manager extends EventEmitter {
  settings: Settings
  instances: Instance[]
  private fails = new Map<string, number>()
  private polling = false
  private pollTimer?: NodeJS.Timeout
  private tailTimer?: NodeJS.Timeout

  constructor(private d: ManagerDeps) {
    super()
    this.settings = d.store.loadSettings()
    this.instances = d.store.loadInstances()
  }

  get pm(): ProcessManager {
    return this.d.pm
  }

  async init(): Promise<void> {
    this.attachLogs()
    // timer chạy trước: adopt lỗi thì app vẫn theo dõi log / trạng thái
    this.tailTimer = setInterval(() => this.d.pm.pollLogs(), 500)
    try {
      await this.d.pm.adopt()
    } finally {
      this.schedulePoll(0)
    }
  }

  dispose(): void {
    clearTimeout(this.pollTimer)
    clearInterval(this.tailTimer)
    this.pollTimer = undefined
    this.tailTimer = undefined
  }

  private schedulePoll(ms: number): void {
    this.pollTimer = setTimeout(async () => {
      await this.poll().catch(() => {})
      if (this.pollTimer === undefined) return
      const fast = this.keys().some(k => this.d.pm.status(k).state === 'starting')
      this.schedulePoll(fast ? 1000 : 5000)
    }, ms)
  }

  keys(): string[] {
    return [...this.instances.map(i => instKey(i.id)), 'mint', 'mint-login', 'tunnel']
  }

  private logFile(key: string): string | null {
    return this.settings.dataDir ? path.join(this.settings.dataDir, 'logs', `${key.replace(':', '-')}.log`) : null
  }

  private attachLogs(): void {
    for (const k of this.keys()) {
      const f = this.logFile(k)
      if (f) this.d.pm.attachLog(k, f)
    }
  }

  private changed(): void {
    this.attachLogs()
    this.emit('state')
  }

  browserPath(): string {
    return resolveTool(this.settings.browserPath, browserCandidates(this.d.env), this.d.exists)
  }

  cloudflaredPath(): string {
    return resolveTool(this.settings.cloudflaredPath, cloudflaredCandidates(this.d.env, this.d.bundledCloudflared ?? ''), this.d.exists)
  }

  state(): AppState {
    return {
      settings: this.settings,
      instances: this.instances,
      statuses: Object.fromEntries(this.keys().map(k => [k, this.d.pm.status(k)])),
      version: this.d.version,
      needsSetup: !this.settings.dataDir,
      defaultDataDir: this.d.defaultDataDir,
      detected: {
        browserPath: this.browserPath(),
        cloudflaredPath: this.cloudflaredPath(),
        cloudflaredBundled: !!this.d.bundledCloudflared && this.cloudflaredPath() === this.d.bundledCloudflared,
        cloudflaredLoggedIn: this.d.exists(certPath(this.d.env)),
        defaultTunnelName: defaultTunnelName(this.d.env),
        backend: this.d.backend.command,
        backendFound: this.d.exists(this.d.backend.command),
      },
    }
  }

  private find(id: string): Instance | undefined {
    return this.instances.find(i => i.id === id)
  }

  /** Đang có process (của app hoặc external) cho key. */
  private busy(key: string): boolean {
    const s = this.d.pm.status(key).state
    return s !== 'stopped' && s !== 'crashed'
  }

  runningKeys(): string[] { return this.d.pm.runningKeys() }
  logs(key: string): string[] { return this.d.pm.logs(key) }
  clearLogs(key: string): void { this.d.pm.clearLogs(key) }
  logPath(key: string): string | null { return this.d.pm.logPath(key) }

  uiUrl(id: string): string | null {
    const i = this.find(id)
    return i ? `http://127.0.0.1:${i.port}/ui/` : null
  }

  suggest(): Instance {
    return suggestInstance(this.instances, this.settings.mint)
  }

  saveInstance(inst: Instance, originalId: string | null): Result {
    const old = originalId === null ? undefined : this.find(originalId)
    if (originalId !== null && !old) return fail('Không tìm thấy instance')
    const others = originalId === null ? this.instances : this.instances.filter(i => i.id !== originalId)
    const errors = validateInstance(inst, others, this.settings.mint)
    if (errors.length) return fail(...errors)
    if (old && this.busy(instKey(old.id)) && LOCKED.some(k => old[k] !== inst[k])) {
      return fail('Dừng instance trước khi đổi ID, port, CDP port, profile hoặc DB')
    }
    const list = old ? this.instances.map(i => (i.id === old.id ? inst : i)) : [...this.instances, inst]
    this.d.store.saveInstances(list)
    this.instances = list
    this.changed()
    return OK
  }

  deleteInstance(id: string): Result {
    if (!this.find(id)) return fail('Không tìm thấy instance')
    if (this.busy(instKey(id))) return fail('Dừng instance trước khi xoá')
    const list = this.instances.filter(i => i.id !== id)
    this.d.store.saveInstances(list)
    this.instances = list
    this.changed()
    return OK
  }

  private preflight(): string[] {
    const e: string[] = []
    if (!this.settings.dataDir) e.push('Chưa chọn thư mục dữ liệu (Settings)')
    if (!this.d.exists(this.d.backend.command)) e.push(`Không tìm thấy backend: ${this.d.backend.command}`)
    return e
  }

  private spawn(o: { key: string; args: string[]; env: Record<string, string>; needsHealth: boolean; command?: string }): Result {
    const command = o.command ?? this.d.backend.command
    const args = o.command ? o.args : [...this.d.backend.prefixArgs, ...o.args]
    try {
      this.d.ensureDir(this.settings.dataDir)
      this.d.pm.start({ key: o.key, command, args, cwd: this.settings.dataDir, env: o.env, logFile: this.logFile(o.key)!, needsHealth: o.needsHealth })
    } catch (e) {
      return fail((e as Error).message)
    }
    this.fails.delete(o.key)
    return OK
  }

  async startInstance(id: string): Promise<Result> {
    const inst = this.find(id)
    if (!inst) return fail('Không tìm thấy instance')
    const key = instKey(id)
    if (this.busy(key)) return OK
    const pre = this.preflight()
    if (pre.length) return fail(...pre)
    const errors = validateInstance(inst, this.instances.filter(i => i.id !== id), this.settings.mint)
    if (errors.length) return fail(...errors)
    const listening = await this.d.listening()
    const pid = listening.get(inst.port)
    if (pid) {
      this.d.pm.setExternal(key, pid)
      return fail(`Port ${inst.port} đang bị process PID ${pid} chiếm`)
    }
    // Relay không mở được thì backend từ chối bật Chrome (không lộ IP thật) → báo ngay
    const relayPid = proxyEnabled(inst.proxy) ? listening.get(relayPort(inst)) : undefined
    if (relayPid) return fail(`Port relay proxy ${relayPort(inst)} đang bị process PID ${relayPid} chiếm`)
    return this.spawn({
      key, args: ['instance', '--port', String(inst.port)],
      env: buildInstanceEnv(this.d.env, inst, this.settings, this.browserPath()), needsHealth: true,
    })
  }

  async stopInstance(id: string): Promise<Result> {
    if (!this.find(id)) return fail('Không tìm thấy instance')
    await this.stopKey(instKey(id))
    return OK
  }

  /** Port mà key đang dùng (instance / mint); undefined cho tunnel, mint-login. */
  private portOf(key: string): number | undefined {
    if (key === 'mint') return this.settings.mint.port
    return this.instances.find(i => instKey(i.id) === key)?.port
  }

  /** Stop; với external phát hiện qua port chỉ kill khi PID vẫn đang nghe đúng port đó. */
  private async stopKey(key: string): Promise<void> {
    const port = this.portOf(key)
    const owner = port === undefined ? undefined : async (pid: number) => (await this.d.listening()).get(port) === pid
    await this.d.pm.stop(key, owner)
  }

  async restartInstance(id: string): Promise<Result> {
    const r = await this.stopInstance(id)
    return r.ok ? this.startInstance(id) : r
  }

  async openChrome(id: string, login: boolean): Promise<Result> {
    const inst = this.find(id)
    if (!inst) return fail('Không tìm thấy instance')
    if (!this.settings.dataDir) return fail('Chưa chọn thư mục dữ liệu (Settings)')
    const browser = this.browserPath()
    if (!browser) return fail('Không tìm thấy Chrome/Edge — đặt đường dẫn trình duyệt trong Settings')
    const listening = await this.d.listening()
    if (listening.has(inst.cdpPort)) return fail(`Chrome của profile này đang mở (CDP port ${inst.cdpPort} đang được dùng)`)
    const proxy = this.chromeProxy(inst, listening)
    if (!proxy.ok) return fail(...(proxy.errors ?? []))
    this.d.launch(browser, chromeArgs({
      dataDir: this.settings.dataDir, profileDir: inst.profileDir, cdpPort: inst.cdpPort, port: inst.port,
      url: login ? 'https://flow.google.com/' : 'about:blank', proxyServer: proxy.value,
    }))
    return OK
  }

  /**
   * --proxy-server cho Chrome mở tay (đăng nhập): phải cùng IP với Chrome backend bật, nếu không
   * backend gắn vào Chrome này sẽ mint bằng IP thật (backend thấy lệch thì kill + bật lại).
   * Instance đang chạy → qua relay của nó; chưa chạy → proxy tĩnh thì đi thẳng, proxy xoay thì chưa có IP.
   */
  private chromeProxy(inst: Instance, listening: Map<number, number>): Result<string | undefined> {
    const p = inst.proxy
    if (!proxyEnabled(p)) return { ok: true, value: undefined }
    const errors = validateProxy(inst)
    if (errors.length) return fail(...errors)
    if (listening.has(relayPort(inst))) return { ok: true, value: relayProxyServer(inst) }
    if (p.mode === 'static' && !proxyHasAuth(p)) return { ok: true, value: parseProxyServer(p.server, p.type) }
    if (p.mode === 'static') return fail('Proxy có user:pass chỉ dùng được qua relay — Start instance trước rồi mở Chrome')
    return fail('Proxy xoay (API) chỉ có IP khi instance đang chạy — Start instance trước rồi mở Chrome để Chrome đi qua relay proxy của nó')
  }

  async checkReady(id: string): Promise<Result<unknown>> {
    const inst = this.find(id)
    if (!inst) return fail('Không tìm thấy instance')
    const s = this.d.pm.status(instKey(id)).state
    if (s !== 'running' && s !== 'external') return fail('Instance chưa chạy')
    const r = await this.d.fetchJson(`http://127.0.0.1:${inst.port}/api/flow/v3/captcha/status`, 60_000)
    return r.ok ? { ok: true, value: r.body } : { ok: false, value: r.body, errors: [r.error ?? `HTTP ${r.status}`] }
  }

  async startMint(): Promise<Result> {
    if (this.busy('mint')) return OK
    const pre = this.preflight()
    if (pre.length) return fail(...pre)
    const errors = validateSettings(this.settings, this.instances)
    if (errors.length) return fail(...errors)
    if (this.busy('mint-login')) return fail('Đang đăng nhập slot mint — đóng cửa sổ Chrome đăng nhập trước')
    const listening = await this.d.listening()
    for (const p of mintPorts(this.settings.mint)) {
      const pid = listening.get(p)
      if (!pid) continue
      if (p === this.settings.mint.port) this.d.pm.setExternal('mint', pid)
      return fail(`Port ${p} đang bị process PID ${pid} chiếm`)
    }
    return this.spawn({
      key: 'mint', args: ['mint', '--port', String(this.settings.mint.port)],
      env: buildMintEnv(this.d.env, this.settings, this.browserPath()), needsHealth: true,
    })
  }

  async stopMint(): Promise<Result> {
    await this.stopKey('mint')
    return OK
  }

  async mintLogin(slot: number): Promise<Result> {
    if (this.busy('mint')) return fail('Dừng mint-service trước khi đăng nhập slot')
    if (this.busy('mint-login')) return fail('Đang có một cửa sổ đăng nhập mint mở')
    const n = mintSlotCount(this.settings.mint)
    if (!Number.isInteger(slot) || slot < 1 || slot > n) return fail(`Slot phải từ 1 đến ${n}`)
    const pre = this.preflight()
    if (pre.length) return fail(...pre)
    return this.spawn({
      key: 'mint-login', args: ['mint-login', String(slot)],
      env: buildMintEnv(this.d.env, this.settings, this.browserPath()), needsHealth: false,
    })
  }

  previewTunnel(): Result<string> {
    return { ok: true, value: buildTunnelYaml(this.settings.tunnel, this.instances) }
  }

  async startTunnel(): Promise<Result> {
    if (this.busy('tunnel')) return OK
    if (!this.settings.dataDir) return fail('Chưa chọn thư mục dữ liệu (Settings)')
    const errors = validateTunnel(this.settings.tunnel, this.instances)
    if (errors.length) return fail(...errors)
    const cf = this.cloudflaredPath()
    if (!cf) return fail('Không tìm thấy cloudflared.exe — cài cloudflared hoặc đặt đường dẫn trong Settings')
    const yml = path.join(this.settings.dataDir, 'cloudflared.yml')
    try {
      this.d.ensureDir(this.settings.dataDir)
      this.d.writeFile(yml, buildTunnelYaml(this.settings.tunnel, this.instances))
    } catch (e) {
      return fail(`Không ghi được ${yml}: ${(e as Error).message}`)
    }
    return this.spawn({ key: 'tunnel', command: cf, args: ['tunnel', '--config', yml, 'run'], env: cleanBaseEnv(this.d.env), needsHealth: false })
  }

  // --- Thiết lập tunnel: login → create → route dns (cloudflared CLI) ---------------------

  private cfRun(args: string[], timeoutMs: number) {
    return (this.d.run ?? runCommand)(this.cloudflaredPath(), args, { timeoutMs, env: cleanBaseEnv(this.d.env) })
  }

  /** `cloudflared tunnel login`: mở trình duyệt, chờ người dùng chọn domain, ghi cert.pem. */
  async tunnelLogin(): Promise<Result<string>> {
    if (!this.cloudflaredPath()) return fail('Không tìm thấy cloudflared.exe')
    const cert = certPath(this.d.env)
    if (this.d.exists(cert)) return { ok: true, value: `Đã đăng nhập (${cert}). Muốn đổi tài khoản: xoá file này rồi đăng nhập lại.` }
    const r = await this.cfRun(['tunnel', 'login'], 5 * 60_000)
    this.changed()
    if (this.d.exists(cert)) return { ok: true, value: `Đăng nhập xong — cert lưu ở ${cert}` }
    const url = parseLoginUrl(r.output)
    if (r.timedOut) return fail(`Hết 5 phút chưa đăng nhập xong.${url ? ` Link đăng nhập: ${url}` : ''}`)
    return fail(`Đăng nhập Cloudflare thất bại: ${lastError(r.output)}${url ? ` — link: ${url}` : ''}`)
  }

  /** `cloudflared tunnel create <name>` rồi tự điền Tunnel ID + file credentials vào Settings. */
  async tunnelCreate(name: string): Promise<Result<{ tunnelId: string; credentialsFile: string }>> {
    name = (name ?? '').trim()
    if (!TUNNEL_NAME_RE.test(name)) return fail('Tên tunnel chỉ gồm chữ, số, ".", "_", "-" (tối đa 64 ký tự)')
    if (!this.cloudflaredPath()) return fail('Không tìm thấy cloudflared.exe')
    if (!this.d.exists(certPath(this.d.env))) return fail('Chưa đăng nhập Cloudflare — làm bước 1 trước')
    if (this.busy('tunnel')) return fail('Dừng tunnel đang chạy trước khi đổi sang tunnel mới')
    const r = await this.cfRun(['tunnel', 'create', name], 60_000)
    const created = parseCreate(r.output)
    if (!created) {
      if (/already exists/i.test(r.output)) return fail(`Tunnel tên "${name}" đã tồn tại trong tài khoản — chọn tên khác`)
      return fail(`Tạo tunnel thất bại: ${lastError(r.output)}`)
    }
    this.settings = { ...this.settings, tunnel: { ...this.settings.tunnel, ...created } }
    this.d.store.saveSettings(this.settings)
    this.changed()
    return { ok: true, value: created }
  }

  /** `cloudflared tunnel route dns` cho từng hostname. KHÔNG ghi đè DNS đã có (có thể đang trỏ máy khác). */
  async tunnelRouteDns(): Promise<Result<RouteResult[]>> {
    const t = this.settings.tunnel
    if (!t.tunnelId) return fail('Chưa có Tunnel ID — tạo tunnel (bước 2) hoặc nhập tay rồi Lưu')
    if (!this.cloudflaredPath()) return fail('Không tìm thấy cloudflared.exe')
    if (!this.d.exists(certPath(this.d.env))) return fail('Chưa đăng nhập Cloudflare — làm bước 1 trước')
    const hosts = this.instances.map(i => i.hostname).filter(Boolean)
    if (!hosts.length) return fail('Chưa instance nào có hostname (đặt ở trang Instances)')
    const out: RouteResult[] = []
    for (const hostname of hosts) {
      const r = await this.cfRun(['tunnel', 'route', 'dns', t.tunnelId, hostname], 60_000)
      const status = classifyRoute(r.code, r.output)
      const message = {
        added: 'Đã tạo CNAME trỏ về tunnel này',
        already: 'Đã trỏ về tunnel này từ trước',
        conflict: 'Hostname đã có bản ghi DNS khác (có thể đang dùng ở máy khác) — không ghi đè; sửa trong Cloudflare nếu chắc chắn',
        error: lastError(r.output),
      }[status]
      out.push({ hostname, status, message })
    }
    return { ok: true, value: out }
  }

  async stopTunnel(): Promise<Result> {
    await this.d.pm.stop('tunnel')
    return OK
  }

  async startAll(): Promise<Result> {
    const errors: string[] = []
    const collect = (label: string, r: Result) => { if (!r.ok) errors.push(...(r.errors ?? []).map(e => `${label}: ${e}`)) }
    if (this.settings.mint.enabled) collect('Mint', await this.startMint())
    const auto = this.instances.filter(i => i.autoStart)
    for (const [n, i] of auto.entries()) {
      const wasBusy = this.busy(instKey(i.id))
      collect(i.name, await this.startInstance(i.id))
      if (!wasBusy && n < auto.length - 1) await this.d.sleep(2000)
    }
    if (this.settings.tunnel.enabled) collect('Tunnel', await this.startTunnel())
    return errors.length ? fail(...errors) : OK
  }

  async stopAll(): Promise<Result> {
    await this.d.pm.stop('tunnel')
    await Promise.all(this.instances.map(i => this.stopKey(instKey(i.id))))
    await this.stopKey('mint')
    await this.d.pm.stop('mint-login')
    return OK
  }

  saveSettings(s: Settings): Result {
    if (s.dataDir !== this.settings.dataDir && this.runningKeys().length) return fail('Dừng tất cả process trước khi đổi thư mục dữ liệu')
    const errors = validateSettings(s, this.instances)
    if (errors.length) return fail(...errors)
    try {
      this.d.ensureDir(s.dataDir)
    } catch (e) {
      return fail(`Không tạo được thư mục dữ liệu: ${(e as Error).message}`)
    }
    this.d.store.saveSettings(s)
    this.settings = s
    this.changed()
    return OK
  }

  async poll(): Promise<void> {
    if (this.polling) return
    this.polling = true
    try {
      const listening = await this.d.listening()
      const checks = this.instances.map(async inst => {
        const key = instKey(inst.id)
        this.d.pm.setExternal(key, listening.get(inst.port))
        if (!listening.has(inst.port)) await this.d.pm.reconcile(key)
        this.d.pm.patch(key, { chromeOpen: listening.has(inst.cdpPort) })
        await this.checkHealth(key, `http://127.0.0.1:${inst.port}/api/health`)
      })
      this.d.pm.setExternal('mint', listening.get(this.settings.mint.port))
      if (!listening.has(this.settings.mint.port)) checks.push(this.d.pm.reconcile('mint'))
      // tunnel / mint-login không có port: chỉ còn cách kiểm PID + image
      checks.push(this.d.pm.reconcile('tunnel'), this.d.pm.reconcile('mint-login'))
      checks.push(this.checkHealth('mint', `http://127.0.0.1:${this.settings.mint.port}/health`))
      await Promise.all(checks)
    } finally {
      this.polling = false
    }
  }

  private async checkHealth(key: string, url: string): Promise<void> {
    const st = this.d.pm.status(key)
    if (st.state !== 'starting' && st.state !== 'running' && st.state !== 'external') return
    const r = await this.d.fetchJson(url, 3000)
    const cur = this.d.pm.status(key)
    if (cur.state !== st.state) return // đổi trạng thái trong lúc chờ
    if (r.ok) {
      this.fails.set(key, 0)
      const degraded = (r.body as { status?: string } | null)?.status === 'degraded'
      const message = degraded ? 'Chưa có slot mint nào ready' : undefined
      this.d.pm.patch(key, cur.state === 'starting' ? { state: 'running', unhealthy: false, message } : { unhealthy: false, message })
      return
    }
    if (cur.state === 'starting') {
      if (Date.now() - (cur.startedAt ?? Date.now()) > STARTING_TIMEOUT_MS) this.d.pm.patch(key, { message: 'Chưa phản hồi /api/health sau 60s' })
      return
    }
    const n = (this.fails.get(key) ?? 0) + 1
    this.fails.set(key, n)
    if (n >= 3) this.d.pm.patch(key, { unhealthy: true })
  }
}
