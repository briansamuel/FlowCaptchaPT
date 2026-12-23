import { describe, expect, it } from 'vitest'
import type { Instance, Settings } from '../src/shared/types'
import { buildInstanceEnv, buildMintEnv, cleanBaseEnv } from '../src/main/env'

const settings: Settings = {
  dataDir: 'D:\\FC', browserPath: '', cloudflaredPath: '', startAllOnLaunch: false,
  mint: { enabled: true, port: 8950, profiles: 'mint-chrome-01:headed', headless: false, clearIntervalMin: 10, baseCdpPort: 19950, extraEnv: { FM_POOL_SIZE: '2' } },
  tunnel: { enabled: false, tunnelId: '', credentialsFile: '', protocol: 'http2' },
}
const inst: Instance = {
  id: '07', name: 'Captcha-07', port: 8905, cdpPort: 19884, profileDir: 'chrome-profile-07',
  dbPath: 'data/flowcaptcha_07.db', hostname: '', clearDataInterval: 1, useMint: false, autoStart: true,
  proxy: { mode: 'none', server: '', apiUrl: '', type: 'http' }, extraEnv: { FC_KEY_RETRY_COUNT: '50' },
}

describe('cleanBaseEnv', () => {
  it('xoá FC_/FM_ (mọi kiểu chữ), giữ biến khác, thêm PYTHONUNBUFFERED', () => {
    const env = cleanBaseEnv({ Path: 'C:\\x', FC_PORT: '1', fm_profiles: 'a', HOME: undefined })
    expect(env).toEqual({ Path: 'C:\\x', PYTHONUNBUFFERED: '1', PYTHONIOENCODING: 'utf-8' })
  })
})

describe('buildInstanceEnv', () => {
  it('gán đủ key quản lý + extraEnv, không có mint URL khi useMint=false', () => {
    const env = buildInstanceEnv({ FC_DB_PATH: 'sai.db' }, inst, settings, 'C:\\chrome.exe')
    expect(env).toMatchObject({
      FC_BASE_DIR: 'D:\\FC', FC_PORT: '8905', FC_DB_PATH: 'data/flowcaptcha_07.db',
      FC_CHROME_PROFILE_DIR: 'chrome-profile-07', FC_BASE_CDP_PORT: '19884',
      FC_CLEAR_DATA_INTERVAL: '1', FC_BROWSER_PATH: 'C:\\chrome.exe', FC_KEY_RETRY_COUNT: '50',
    })
    expect(env.FC_MINT_SERVICE_URL).toBeUndefined()
  })
  it('useMint → FC_MINT_SERVICE_URL theo port mint', () => {
    expect(buildInstanceEnv({}, { ...inst, useMint: true }, settings, '').FC_MINT_SERVICE_URL).toBe('http://127.0.0.1:8950')
  })
  it('không có browserPath → không đặt FC_BROWSER_PATH', () => {
    expect(buildInstanceEnv({}, inst, settings, '').FC_BROWSER_PATH).toBeUndefined()
  })
  it('proxy none → không có biến FC_PROXY* nào (kể cả biến hệ thống)', () => {
    const env = buildInstanceEnv({ FC_PROXY: '6.6.6.6:1' }, inst, settings, '')
    expect(Object.keys(env).filter(k => k.startsWith('FC_PROXY'))).toEqual([])
  })
  it('proxy tĩnh → FC_PROXY + loại + relay = CDP + 10000', () => {
    const env = buildInstanceEnv({}, { ...inst, proxy: { mode: 'static', server: ' 1.2.3.4:8080 ', apiUrl: 'https://bo-qua', type: 'socks5' } }, settings, '')
    expect(env).toMatchObject({ FC_PROXY: '1.2.3.4:8080', FC_PROXY_TYPE: 'socks5', FC_PROXY_LOCAL_PORT: '29884' })
    expect(env.FC_PROXY_API_URL).toBeUndefined()
  })
  it('proxy API xoay → FC_PROXY_API_URL, không đặt FC_PROXY', () => {
    const env = buildInstanceEnv({}, { ...inst, proxy: { mode: 'api', server: '1.2.3.4:8080', apiUrl: 'https://proxyxoay.shop/api/get.php?key=k', type: 'http' } }, settings, '')
    expect(env).toMatchObject({ FC_PROXY_API_URL: 'https://proxyxoay.shop/api/get.php?key=k', FC_PROXY_TYPE: 'http', FC_PROXY_LOCAL_PORT: '29884' })
    expect(env.FC_PROXY).toBeUndefined()
  })
})

describe('buildMintEnv', () => {
  it('gán key FM_ + extraEnv', () => {
    expect(buildMintEnv({}, settings, 'C:\\chrome.exe')).toMatchObject({
      FM_BASE_DIR: 'D:\\FC', FM_PORT: '8950', FM_PROFILES: 'mint-chrome-01:headed', FM_HEADLESS: 'false',
      FM_CLEAR_INTERVAL_MIN: '10', FM_BASE_CDP_PORT: '19950', FM_BROWSER_PATH: 'C:\\chrome.exe', FM_POOL_SIZE: '2',
    })
  })
})
