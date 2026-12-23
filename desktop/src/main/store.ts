import fs from 'node:fs'
import path from 'node:path'
import { DEFAULT_PROXY, PROXY_ENV_KEYS } from '../shared/proxy'
import type { Instance, InstanceProxy, ProxyMode, ProxyType, Settings } from '../shared/types'

export const DEFAULT_SETTINGS: Settings = {
  dataDir: '',
  browserPath: '',
  cloudflaredPath: '',
  startAllOnLaunch: false,
  mint: {
    enabled: false, port: 8950, profiles: 'mint-chrome-01:headed,mint-chrome-02:headless',
    headless: false, clearIntervalMin: 10, baseCdpPort: 19950, extraEnv: {},
  },
  tunnel: { enabled: false, tunnelId: '', credentialsFile: '', protocol: 'http2' },
}

function strMap(v: unknown): Record<string, string> {
  if (!v || typeof v !== 'object' || Array.isArray(v)) return {}
  return Object.fromEntries(Object.entries(v as Record<string, unknown>).map(([k, x]) => [k, String(x)]))
}

/** Trường `proxy`; bản cũ đặt proxy qua extraEnv (FC_PROXY…) → chuyển sang và xoá khỏi extraEnv. */
function normalizeProxy(raw: unknown, extraEnv: Record<string, string>): InstanceProxy {
  const legacy = { ...extraEnv }
  for (const k of PROXY_ENV_KEYS) delete extraEnv[k]
  const type = (v: unknown): ProxyType => (String(v ?? '').toLowerCase() === 'socks5' ? 'socks5' : 'http')
  if (raw && typeof raw === 'object' && !Array.isArray(raw)) {
    const p = raw as Record<string, unknown>
    const mode: ProxyMode = p.mode === 'static' || p.mode === 'api' ? p.mode : 'none'
    return { mode, server: String(p.server ?? ''), apiUrl: String(p.apiUrl ?? ''), type: type(p.type) }
  }
  const server = legacy.FC_PROXY?.trim() ?? ''
  const apiUrl = legacy.FC_PROXY_API_URL?.trim() ?? ''
  if (!server && !apiUrl) return { ...DEFAULT_PROXY }
  return { mode: server ? 'static' : 'api', server, apiUrl, type: type(legacy.FC_PROXY_TYPE) }
}

function normalizeInstance(r: Record<string, unknown>): Instance {
  const extraEnv = strMap(r.extraEnv)
  const proxy = normalizeProxy(r.proxy, extraEnv)
  return {
    id: String(r.id ?? ''),
    name: String(r.name ?? r.id ?? ''),
    port: Number(r.port),
    cdpPort: Number(r.cdpPort),
    profileDir: String(r.profileDir ?? ''),
    dbPath: String(r.dbPath ?? ''),
    hostname: String(r.hostname ?? ''),
    clearDataInterval: Number(r.clearDataInterval ?? 1),
    useMint: r.useMint === true,
    autoStart: r.autoStart !== false,
    proxy,
    extraEnv,
  }
}

export class Store {
  constructor(private readonly dir: string) {}

  private file(name: string): string {
    return path.join(this.dir, name)
  }

  private read(name: string): unknown {
    const f = this.file(name)
    let text: string
    try {
      text = fs.readFileSync(f, 'utf8')
    } catch {
      return undefined
    }
    try {
      return JSON.parse(text)
    } catch {
      // Giữ bản hỏng để lần lưu sau không xoá mất dữ liệu người dùng
      try { fs.copyFileSync(f, f + '.broken') } catch { /* bỏ qua */ }
      return undefined
    }
  }

  private write(name: string, data: unknown): void {
    fs.mkdirSync(this.dir, { recursive: true })
    const tmp = this.file(name + '.tmp')
    fs.writeFileSync(tmp, JSON.stringify(data, null, 2), 'utf8')
    fs.renameSync(tmp, this.file(name))
  }

  loadSettings(): Settings {
    const raw = this.read('settings.json')
    const r = raw && typeof raw === 'object' && !Array.isArray(raw) ? (raw as Partial<Settings>) : {}
    return {
      ...DEFAULT_SETTINGS,
      ...r,
      mint: { ...DEFAULT_SETTINGS.mint, ...(r.mint ?? {}), extraEnv: strMap(r.mint?.extraEnv) },
      tunnel: { ...DEFAULT_SETTINGS.tunnel, ...(r.tunnel ?? {}) },
    }
  }

  saveSettings(s: Settings): void {
    this.write('settings.json', s)
  }

  loadInstances(): Instance[] {
    const raw = this.read('instances.json')
    if (!Array.isArray(raw)) return []
    return raw.filter(x => x && typeof x === 'object').map(x => normalizeInstance(x as Record<string, unknown>))
  }

  saveInstances(list: Instance[]): void {
    this.write('instances.json', list)
  }
}
