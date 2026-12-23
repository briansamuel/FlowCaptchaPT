/** Phân tích output của `cloudflared tunnel login | create | route dns` (cloudflared 2025.x). */

export const TUNNEL_NAME_RE = /^[A-Za-z0-9._-]{1,64}$/

/** cert.pem do `cloudflared tunnel login` tạo — có file này là đã đăng nhập (dùng cho create / route dns). */
export function certPath(env: NodeJS.ProcessEnv): string {
  if (env.TUNNEL_ORIGIN_CERT) return env.TUNNEL_ORIGIN_CERT
  const home = env.USERPROFILE || env.HOME || ''
  return `${home}\\.cloudflared\\cert.pem`
}

/** Tên tunnel gợi ý: flowcaptcha-<tên máy>, chỉ giữ ký tự hợp lệ. */
export function defaultTunnelName(env: NodeJS.ProcessEnv): string {
  const host = (env.COMPUTERNAME || 'may').toLowerCase().replace(/[^a-z0-9-]/g, '-').replace(/-+/g, '-').replace(/^-|-$/g, '')
  return `flowcaptcha-${host || 'may'}`.slice(0, 64)
}

/** Link đăng nhập cloudflared in ra (trình duyệt thường tự mở; link để người dùng mở tay nếu không). */
export function parseLoginUrl(output: string): string | null {
  return output.match(/https:\/\/dash\.cloudflare\.com\/argotunnel\S*/)?.[0] ?? null
}

/** "Tunnel credentials written to <path>.json" + "Created tunnel <name> with id <uuid>". */
export function parseCreate(output: string): { tunnelId: string; credentialsFile: string } | null {
  const id = output.match(/Created tunnel \S+ with id ([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})/i)?.[1]
  const cred = output.match(/Tunnel credentials written to (.+?\.json)/i)?.[1]?.trim()
  return id && cred ? { tunnelId: id, credentialsFile: cred } : null
}

export type RouteStatus = 'added' | 'already' | 'conflict' | 'error'

/** Kết quả `cloudflared tunnel route dns <tunnel> <hostname>` (không dùng --overwrite-dns). */
export function classifyRoute(code: number | null, output: string): RouteStatus {
  if (/already configured to route to your tunnel/i.test(output)) return 'already'
  if (/record with that host already exists|already exists/i.test(output)) return 'conflict'
  if (code === 0 && /Added CNAME/i.test(output)) return 'added'
  return code === 0 ? 'added' : 'error'
}

/** Dòng lỗi có ý nghĩa nhất trong output (bỏ dòng log INF). */
export function lastError(output: string): string {
  const lines = output.split(/\r?\n/).map(s => s.trim()).filter(Boolean)
  const err = [...lines].reverse().find(l => /\b(ERR|error|failed|Failed)\b/.test(l))
  return (err ?? lines[lines.length - 1] ?? '').slice(0, 300)
}
