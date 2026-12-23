import type { Instance, InstanceProxy, ProxyType } from './types'

export const DEFAULT_PROXY: InstanceProxy = { mode: 'none', server: '', apiUrl: '', type: 'http' }

/** Biến proxy app tự quản lý — chuyển từ extraEnv cũ sang trường `proxy` khi đọc instances.json. */
export const PROXY_ENV_KEYS = ['FC_PROXY', 'FC_PROXY_API_URL', 'FC_PROXY_TYPE', 'FC_PROXY_LOCAL_PORT'] as const

/** Relay TCP của backend (Chrome luôn trỏ vào đây) = CDP port + 10000, như mặc định backend. */
export const RELAY_OFFSET = 10000
export const relayPort = (inst: Pick<Instance, 'cdpPort'>): number => inst.cdpPort + RELAY_OFFSET

export const proxyEnabled = (p: InstanceProxy): boolean => p.mode !== 'none'

// Không có "https": relay chỉ chuyển tiếp TCP. Giống _SCHEMES của backend.
const SCHEMES = ['http', 'socks4', 'socks5']
const CREDS_ERR = 'proxy SOCKS có user:pass chưa hỗ trợ — chỉ proxy HTTP có user:pass'

/**
 * Như parse_proxy_auth của backend → { server: "scheme://h:p", auth: "user:pass" | null }. Sai → throw.
 * Nhận: "1.2.3.4:8080" | "socks5://h:p" | "h:p::" (proxyxoay) | "h:p:user:pass" | "http://user:pass@h:p".
 * Proxy HTTP có user:pass chạy qua relay của backend (relay chèn Proxy-Authorization).
 */
export function parseProxy(raw: string, defaultType: ProxyType): { server: string; auth: string | null } {
  let rest = raw.trim()
  let scheme: string = defaultType
  const i = rest.indexOf('://')
  if (i >= 0) {
    scheme = rest.slice(0, i).toLowerCase()
    rest = rest.slice(i + 3)
  }
  if (!SCHEMES.includes(scheme)) throw new Error(`scheme "${scheme}" không hỗ trợ (dùng ${SCHEMES.join(', ')})`)
  let auth: string | null = null
  const at = rest.lastIndexOf('@')
  if (at >= 0) {
    auth = decodeURIComponent(rest.slice(0, at)) || null
    rest = rest.slice(at + 1)
  }
  const parts = rest.split(':')
  const port = Number(parts[1])
  if (parts.length < 2 || !parts[0] || !/^\d+$/.test(parts[1] ?? '') || port < 1 || port > 65535) {
    throw new Error(`địa chỉ "${raw.trim()}" không hợp lệ (cần host:port)`)
  }
  if (parts.slice(2).some(Boolean)) {
    if (auth || parts.length !== 4 || !parts[2]) throw new Error(`địa chỉ "${raw.trim()}" không hợp lệ (dùng host:port:user:pass)`)
    auth = `${parts[2]}:${parts[3]}`
  }
  if (auth && scheme !== 'http') throw new Error(CREDS_ERR)
  return { server: `${scheme}://${parts[0]}:${parts[1]}`, auth }
}

/** "scheme://h:p" (bỏ user:pass). */
export function parseProxyServer(raw: string, defaultType: ProxyType): string {
  return parseProxy(raw, defaultType).server
}

/** Proxy tĩnh có user:pass → Chrome bắt buộc đi qua relay (nối thẳng sẽ bật hộp thoại hỏi mật khẩu). */
export function proxyHasAuth(p: InstanceProxy): boolean {
  if (p.mode !== 'static') return false
  try { return !!parseProxy(p.server, p.type).auth } catch { return false }
}

/** Giá trị --proxy-server khi Chrome đi qua relay của backend (cùng scheme với upstream). */
export function relayProxyServer(inst: Pick<Instance, 'cdpPort' | 'proxy'>): string {
  const p = inst.proxy
  const scheme = p.mode === 'static' ? parseProxyServer(p.server, p.type).split('://')[0] : p.type
  return `${scheme}://127.0.0.1:${relayPort(inst)}`
}

/** Mô tả ngắn cho UI — không bao giờ in URL API (có key) hay mật khẩu proxy. */
export function describeProxy(p: InstanceProxy): string {
  if (p.mode === 'static') {
    try {
      const { server, auth } = parseProxy(p.server, p.type)
      return auth ? `${server} · user ${auth.split(':')[0]}` : server
    } catch { return 'proxy tĩnh (địa chỉ sai)' }
  }
  if (p.mode === 'api') {
    try { return `API xoay · ${new URL(p.apiUrl.trim()).host} · ${p.type}` } catch { return `API xoay · ${p.type}` }
  }
  return ''
}
