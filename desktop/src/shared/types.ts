export type ProxyMode = 'none' | 'static' | 'api'
export type ProxyType = 'http' | 'socks5'

/** Proxy riêng của instance → FC_PROXY / FC_PROXY_API_URL / FC_PROXY_TYPE (backend app/captcha/proxy.py). */
export interface InstanceProxy {
  mode: ProxyMode
  /** Proxy tĩnh: "1.2.3.4:8080" | "socks5://1.2.3.4:1080" (chỉ proxy whitelist IP, không user:pass). */
  server: string
  /** API proxy xoay (định dạng proxyxoay.shop). Có key bên trong — không log. */
  apiUrl: string
  /** Scheme khi địa chỉ không ghi scheme / trường lấy từ API (proxyhttp | proxysocks5). */
  type: ProxyType
}

export interface Instance {
  id: string
  name: string
  port: number
  cdpPort: number
  profileDir: string
  dbPath: string
  hostname: string
  clearDataInterval: number
  useMint: boolean
  autoStart: boolean
  proxy: InstanceProxy
  extraEnv: Record<string, string>
}

export interface MintSettings {
  enabled: boolean
  port: number
  profiles: string
  headless: boolean
  clearIntervalMin: number
  baseCdpPort: number
  extraEnv: Record<string, string>
}

export interface TunnelSettings {
  enabled: boolean
  tunnelId: string
  credentialsFile: string
  protocol: 'http2' | 'quic'
}

export interface Settings {
  dataDir: string
  browserPath: string
  cloudflaredPath: string
  startAllOnLaunch: boolean
  mint: MintSettings
  tunnel: TunnelSettings
}

export type ProcState = 'stopped' | 'starting' | 'running' | 'stopping' | 'crashed' | 'external'

export interface ProcStatus {
  key: string // "inst:<id>" | "mint" | "mint-login" | "tunnel"
  state: ProcState
  pid?: number
  startedAt?: number
  lastLines?: string[]
  unhealthy?: boolean
  chromeOpen?: boolean
  message?: string
}

export interface AppState {
  settings: Settings
  instances: Instance[]
  statuses: Record<string, ProcStatus>
  version: string
  needsSetup: boolean
  defaultDataDir: string
  detected: {
    browserPath: string
    cloudflaredPath: string
    /** cloudflared đang dùng là bản đóng gói kèm app (máy không cài sẵn). */
    cloudflaredBundled: boolean
    /** Có cert.pem của `cloudflared tunnel login` — cần cho tạo tunnel / DNS. */
    cloudflaredLoggedIn: boolean
    defaultTunnelName: string
    backend: string
    backendFound: boolean
  }
}

export interface RouteResult {
  hostname: string
  status: 'added' | 'already' | 'conflict' | 'error'
  message: string
}

export interface Result<T = void> {
  ok: boolean
  errors?: string[]
  value?: T
}

export const instKey = (id: string): string => `inst:${id}`

export const MANAGED_INSTANCE_KEYS = [
  'FC_BASE_DIR', 'FC_PORT', 'FC_DB_PATH', 'FC_CHROME_PROFILE_DIR', 'FC_BASE_CDP_PORT',
  'FC_BROWSER_PATH', 'FC_CLEAR_DATA_INTERVAL', 'FC_MINT_SERVICE_URL',
  'FC_PROXY', 'FC_PROXY_API_URL', 'FC_PROXY_TYPE', 'FC_PROXY_LOCAL_PORT',
] as const

export const MANAGED_MINT_KEYS = [
  'FM_BASE_DIR', 'FM_PORT', 'FM_PROFILES', 'FM_HEADLESS', 'FM_CLEAR_INTERVAL_MIN',
  'FM_BROWSER_PATH', 'FM_BASE_CDP_PORT',
] as const

export interface Api {
  getState(): Promise<AppState>
  suggestInstance(): Promise<Instance>
  saveInstance(inst: Instance, originalId: string | null): Promise<Result>
  deleteInstance(id: string): Promise<Result>
  startInstance(id: string): Promise<Result>
  stopInstance(id: string): Promise<Result>
  restartInstance(id: string): Promise<Result>
  openChrome(id: string, login: boolean): Promise<Result>
  checkReady(id: string): Promise<Result<unknown>>
  openUi(id: string): Promise<Result>
  startAll(): Promise<Result>
  stopAll(): Promise<Result>
  startMint(): Promise<Result>
  stopMint(): Promise<Result>
  mintLogin(slot: number): Promise<Result>
  startTunnel(): Promise<Result>
  stopTunnel(): Promise<Result>
  previewTunnel(): Promise<Result<string>>
  tunnelLogin(): Promise<Result<string>>
  tunnelCreate(name: string): Promise<Result<{ tunnelId: string; credentialsFile: string }>>
  tunnelRouteDns(): Promise<Result<RouteResult[]>>
  saveSettings(s: Settings): Promise<Result>
  chooseDirectory(current: string): Promise<string | null>
  chooseFile(current: string): Promise<string | null>
  getLogs(key: string): Promise<string[]>
  clearLogs(key: string): Promise<void>
  openLogFile(key: string): Promise<void>
  onStatus(cb: (s: ProcStatus) => void): () => void
  onLog(cb: (key: string, lines: string[]) => void): () => void
  onStateChanged(cb: () => void): () => void
}
