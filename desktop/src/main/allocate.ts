import { DEFAULT_PROXY, proxyEnabled, relayPort } from '../shared/proxy'
import type { Instance, MintSettings } from '../shared/types'
import { mintPorts } from './validate'

const BASE_PORT = 8899
const BASE_CDP = 19284
const CDP_STEP = 100

const pad = (n: number): string => String(n).padStart(2, '0')

export function suggestInstance(existing: Instance[], mint: MintSettings): Instance {
  const used = new Set<number>(mintPorts(mint))
  for (const i of existing) {
    used.add(i.port)
    used.add(i.cdpPort)
    if (proxyEnabled(i.proxy)) used.add(relayPort(i))
  }
  const ids = new Set(existing.map(i => i.id))
  let n = existing.reduce((mx, i) => (/^\d+$/.test(i.id) ? Math.max(mx, Number(i.id)) : mx), 0) + 1
  while (ids.has(pad(n))) n++
  const id = pad(n)

  let port = BASE_PORT
  while (used.has(port)) port++
  used.add(port)

  let cdpPort = existing.length ? Math.max(...existing.map(i => i.cdpPort)) + CDP_STEP : BASE_CDP
  while (used.has(cdpPort)) cdpPort += CDP_STEP

  return {
    id, name: `Captcha-${id}`, port, cdpPort, profileDir: `chrome-profile-${id}`,
    dbPath: `data/flowcaptcha_${id}.db`, hostname: '', clearDataInterval: 1, useMint: false,
    autoStart: true, proxy: { ...DEFAULT_PROXY }, extraEnv: {},
  }
}
