import { parseProxyServer, proxyEnabled, RELAY_OFFSET, relayPort } from '../shared/proxy'
import type { Instance, MintSettings, Settings, TunnelSettings } from '../shared/types'
import { MANAGED_INSTANCE_KEYS, MANAGED_MINT_KEYS } from '../shared/types'

const ID_RE = /^[A-Za-z0-9_-]{1,32}$/
const ENV_KEY_RE = /^(FC|FM)_[A-Z0-9_]+$/
const HOST_RE = /^[a-z0-9.-]+$/i

const validPort = (n: number): boolean => Number.isInteger(n) && n >= 1024 && n <= 65535
const norm = (p: string): string => p.replace(/\\/g, '/').toLowerCase()

export function mintProfileNames(m: MintSettings): string[] {
  return m.profiles.split(',').map(s => s.trim()).filter(Boolean).map(s => s.split(':')[0].trim())
}

export function mintSlotCount(m: MintSettings): number {
  return mintProfileNames(m).length
}

/** Port mint-service chiếm: port HTTP + CDP của từng slot (baseCdpPort + i). */
export function mintPorts(m: MintSettings): number[] {
  const out = [m.port]
  for (let i = 0; i < mintSlotCount(m); i++) out.push(m.baseCdpPort + i)
  return out
}

export function isSafeRelPath(p: string): boolean {
  if (!p || p.trim() !== p) return false
  if (/^[A-Za-z]:/.test(p) || p.startsWith('/') || p.startsWith('\\')) return false
  return !p.split(/[\\/]/).some(seg => seg === '..' || seg === '')
}

export function validateEnvMap(env: Record<string, string>, managed: readonly string[]): string[] {
  const errs: string[] = []
  for (const k of Object.keys(env)) {
    if (!ENV_KEY_RE.test(k)) errs.push(`Biến môi trường "${k}" không hợp lệ (phải dạng FC_XXX hoặc FM_XXX)`)
    else if (managed.includes(k)) errs.push(`Biến "${k}" do app quản lý, không được ghi đè`)
  }
  return errs
}

/** Port instance chiếm: API, CDP và relay proxy (nếu bật proxy). */
export function instancePorts(i: Instance): number[] {
  return proxyEnabled(i.proxy) ? [i.port, i.cdpPort, relayPort(i)] : [i.port, i.cdpPort]
}

export function validateProxy(inst: Instance): string[] {
  const p = inst.proxy
  if (!proxyEnabled(p)) return []
  const errs: string[] = []
  if (p.type !== 'http' && p.type !== 'socks5') errs.push('Loại proxy phải là http hoặc socks5')
  if (p.mode === 'static') {
    if (!p.server.trim()) errs.push('Chưa nhập địa chỉ proxy')
    else {
      try { parseProxyServer(p.server, p.type) } catch (e) { errs.push(`Proxy: ${(e as Error).message}`) }
    }
  } else {
    let ok = false
    try { ok = /^https?:$/.test(new URL(p.apiUrl.trim()).protocol) } catch { /* sai URL */ }
    if (!ok) errs.push('URL API proxy phải dạng http(s)://…')
  }
  const relay = relayPort(inst)
  if (relay > 65535) errs.push(`Relay proxy dùng port CDP + ${RELAY_OFFSET} = ${relay} > 65535 — giảm CDP port`)
  else if (relay === inst.port) errs.push(`Port API trùng port relay proxy (${relay})`)
  return errs
}

/** `others` = các instance khác (đã loại bản gốc khi đang sửa). */
export function validateInstance(inst: Instance, others: Instance[], mint: MintSettings): string[] {
  const errs: string[] = []
  if (!ID_RE.test(inst.id)) errs.push('ID chỉ gồm chữ, số, "-", "_" (tối đa 32 ký tự)')
  if (!inst.name.trim()) errs.push('Tên không được để trống')
  if (!validPort(inst.port)) errs.push('Port phải trong khoảng 1024–65535')
  if (!validPort(inst.cdpPort)) errs.push('CDP port phải trong khoảng 1024–65535')
  if (inst.port === inst.cdpPort) errs.push('Port và CDP port không được trùng nhau')
  if (!isSafeRelPath(inst.profileDir)) errs.push('Thư mục profile phải là đường dẫn tương đối, không chứa ".."')
  if (!isSafeRelPath(inst.dbPath)) errs.push('Đường dẫn DB phải là đường dẫn tương đối, không chứa ".."')
  if (!Number.isFinite(inst.clearDataInterval) || inst.clearDataInterval < 0) errs.push('Chu kỳ xoá dữ liệu phải ≥ 0')
  if (inst.hostname && !HOST_RE.test(inst.hostname)) errs.push('Hostname không hợp lệ')

  if (others.some(o => o.id === inst.id)) errs.push(`ID "${inst.id}" đã tồn tại`)
  errs.push(...validateProxy(inst))
  const taken = new Map<number, string>()
  for (const o of others) for (const p of instancePorts(o)) taken.set(p, o.name)
  for (const p of mintPorts(mint)) taken.set(p, 'Mint-service')
  for (const p of instancePorts(inst)) {
    const who = taken.get(p)
    if (who) errs.push(`Port ${p}${p === relayPort(inst) && proxyEnabled(inst.proxy) ? ' (relay proxy)' : ''} đã được dùng bởi ${who}`)
  }
  if (others.some(o => norm(o.profileDir) === norm(inst.profileDir))) errs.push(`Thư mục profile "${inst.profileDir}" đã được instance khác dùng`)
  if (mintProfileNames(mint).some(n => norm(n) === norm(inst.profileDir))) errs.push(`Thư mục profile "${inst.profileDir}" đang là profile của mint-service`)
  if (others.some(o => norm(o.dbPath) === norm(inst.dbPath))) errs.push(`DB "${inst.dbPath}" đã được instance khác dùng`)
  if (inst.hostname && others.some(o => o.hostname.toLowerCase() === inst.hostname.toLowerCase())) errs.push(`Hostname "${inst.hostname}" đã được instance khác dùng`)
  errs.push(...validateEnvMap(inst.extraEnv, MANAGED_INSTANCE_KEYS))
  return errs
}

export function validateSettings(s: Settings, instances: Instance[]): string[] {
  const errs: string[] = []
  if (!/^[A-Za-z]:[\\/]/.test(s.dataDir)) errs.push('Thư mục dữ liệu phải là đường dẫn tuyệt đối (vd D:\\FlowCaptchaData)')
  const m = s.mint
  if (!validPort(m.port)) errs.push('Port mint-service phải trong khoảng 1024–65535')
  if (!validPort(m.baseCdpPort)) errs.push('CDP port gốc của mint phải trong khoảng 1024–65535')
  if (mintSlotCount(m) === 0) errs.push('Mint cần ít nhất 1 profile')
  for (const name of mintProfileNames(m)) if (!isSafeRelPath(name)) errs.push(`Profile mint "${name}" không hợp lệ`)
  if (!Number.isFinite(m.clearIntervalMin) || m.clearIntervalMin < 0) errs.push('Chu kỳ xoá dữ liệu mint phải ≥ 0')
  const used = new Map<number, string>()
  for (const i of instances) for (const p of instancePorts(i)) used.set(p, i.name)
  for (const p of mintPorts(m)) {
    const who = used.get(p)
    if (who) errs.push(`Port ${p} của mint trùng với ${who}`)
  }
  errs.push(...validateEnvMap(m.extraEnv, MANAGED_MINT_KEYS))
  return errs
}

export function validateTunnel(t: TunnelSettings, instances: Instance[]): string[] {
  const errs: string[] = []
  if (!t.tunnelId.trim()) errs.push('Chưa nhập Tunnel ID')
  if (!t.credentialsFile.trim()) errs.push('Chưa chọn file credentials')
  if (!instances.some(i => i.hostname)) errs.push('Chưa có instance nào có hostname')
  return errs
}
