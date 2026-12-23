import { proxyEnabled, relayPort } from '../shared/proxy'
import type { Instance, Settings } from '../shared/types'

/** Env hệ thống trừ FC_* / FM_* (tránh lẫn cấu hình máy) + cờ để Python ghi log ngay, UTF-8. */
export function cleanBaseEnv(base: NodeJS.ProcessEnv): Record<string, string> {
  const out: Record<string, string> = {}
  for (const [k, v] of Object.entries(base)) {
    if (v === undefined || /^(FC|FM)_/i.test(k)) continue
    out[k] = v
  }
  out.PYTHONUNBUFFERED = '1'
  out.PYTHONIOENCODING = 'utf-8'
  return out
}

export function buildInstanceEnv(base: NodeJS.ProcessEnv, inst: Instance, s: Settings, browserPath: string): Record<string, string> {
  const env = { ...cleanBaseEnv(base), ...inst.extraEnv }
  env.FC_BASE_DIR = s.dataDir
  env.FC_PORT = String(inst.port)
  env.FC_DB_PATH = inst.dbPath
  env.FC_CHROME_PROFILE_DIR = inst.profileDir
  env.FC_BASE_CDP_PORT = String(inst.cdpPort)
  env.FC_CLEAR_DATA_INTERVAL = String(inst.clearDataInterval)
  if (browserPath) env.FC_BROWSER_PATH = browserPath
  if (inst.useMint) env.FC_MINT_SERVICE_URL = `http://127.0.0.1:${s.mint.port}`
  const p = inst.proxy
  if (p.mode === 'static') env.FC_PROXY = p.server.trim()
  else if (p.mode === 'api') env.FC_PROXY_API_URL = p.apiUrl.trim()
  if (proxyEnabled(p)) {
    env.FC_PROXY_TYPE = p.type
    env.FC_PROXY_LOCAL_PORT = String(relayPort(inst))
  }
  return env
}

export function buildMintEnv(base: NodeJS.ProcessEnv, s: Settings, browserPath: string): Record<string, string> {
  const m = s.mint
  const env = { ...cleanBaseEnv(base), ...m.extraEnv }
  env.FM_BASE_DIR = s.dataDir
  env.FM_PORT = String(m.port)
  env.FM_PROFILES = m.profiles
  env.FM_HEADLESS = m.headless ? 'true' : 'false'
  env.FM_CLEAR_INTERVAL_MIN = String(m.clearIntervalMin)
  env.FM_BASE_CDP_PORT = String(m.baseCdpPort)
  if (browserPath) env.FM_BROWSER_PATH = browserPath
  return env
}
