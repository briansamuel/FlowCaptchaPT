import { describe, expect, it } from 'vitest'
import type { Instance, MintSettings, Settings } from '../src/shared/types'
import { isSafeRelPath, mintPorts, validateInstance, validateSettings, validateTunnel } from '../src/main/validate'

const mint: MintSettings = {
  enabled: false, port: 8950, profiles: 'mint-chrome-01:headed,mint-chrome-02:headless',
  headless: false, clearIntervalMin: 10, baseCdpPort: 19950, extraEnv: {},
}

const inst = (o: Partial<Instance> = {}): Instance => ({
  id: '01', name: 'Captcha-01', port: 8899, cdpPort: 19284, profileDir: 'chrome-profile-01',
  dbPath: 'data/flowcaptcha_01.db', hostname: '', clearDataInterval: 1, useMint: false,
  autoStart: true, proxy: { mode: 'none', server: '', apiUrl: '', type: 'http' }, extraEnv: {}, ...o,
})

describe('mintPorts', () => {
  it('gồm port HTTP và dải CDP theo số slot', () => {
    expect(mintPorts(mint)).toEqual([8950, 19950, 19951])
  })
})

describe('isSafeRelPath', () => {
  it.each(['chrome-profile-01', 'data/flowcaptcha.db', 'data\\x.db'])('chấp nhận %s', p => {
    expect(isSafeRelPath(p)).toBe(true)
  })
  it.each(['', '../x', 'a/../b', 'C:\\x', '/abs', '\\abs', 'a//b', ' a'])('từ chối %s', p => {
    expect(isSafeRelPath(p)).toBe(false)
  })
})

describe('validateInstance', () => {
  it('instance hợp lệ → không lỗi', () => {
    expect(validateInstance(inst(), [], mint)).toEqual([])
  })
  it('trùng ID / port / CDP / profile / DB / hostname với instance khác', () => {
    const other = inst({ name: 'Khác', hostname: 'a.example.com' })
    const errs = validateInstance(inst({ hostname: 'A.example.com' }), [other], mint)
    expect(errs.join('\n')).toMatch(/ID "01" đã tồn tại/)
    expect(errs.join('\n')).toMatch(/Port 8899 đã được dùng bởi Khác/)
    expect(errs.join('\n')).toMatch(/Port 19284 đã được dùng bởi Khác/)
    expect(errs.join('\n')).toMatch(/profile/i)
    expect(errs.join('\n')).toMatch(/DB/)
    expect(errs.join('\n')).toMatch(/Hostname/)
  })
  it('port trùng port của mint-service hoặc dải CDP mint', () => {
    const errs = validateInstance(inst({ port: 8950, cdpPort: 19951 }), [], mint)
    expect(errs).toContain('Port 8950 đã được dùng bởi Mint-service')
    expect(errs).toContain('Port 19951 đã được dùng bởi Mint-service')
  })
  it('profile trùng profile mint', () => {
    expect(validateInstance(inst({ profileDir: 'mint-chrome-01' }), [], mint).join()).toMatch(/mint/i)
  })
  it('port ngoài khoảng, port = CDP, ID sai, đường dẫn có ..', () => {
    const errs = validateInstance(inst({ id: 'a b', port: 80, cdpPort: 80, dbPath: '../x.db' }), [], mint)
    expect(errs.length).toBeGreaterThanOrEqual(4)
  })
  it('extraEnv sai dạng hoặc ghi đè key do app quản lý', () => {
    const errs = validateInstance(inst({ extraEnv: { foo: '1', FC_PORT: '1', FC_KEY_RETRY_COUNT: '50' } }), [], mint)
    expect(errs).toEqual([
      'Biến môi trường "foo" không hợp lệ (phải dạng FC_XXX hoặc FM_XXX)',
      'Biến "FC_PORT" do app quản lý, không được ghi đè',
    ])
  })
})

describe('validateSettings', () => {
  const s = (o: Partial<Settings> = {}): Settings => ({
    dataDir: 'D:\\FlowCaptchaData', browserPath: '', cloudflaredPath: '', startAllOnLaunch: false,
    mint, tunnel: { enabled: false, tunnelId: '', credentialsFile: '', protocol: 'http2' }, ...o,
  })
  it('hợp lệ', () => expect(validateSettings(s(), [inst()])).toEqual([]))
  it('dataDir phải tuyệt đối', () => expect(validateSettings(s({ dataDir: 'data' }), []).join()).toMatch(/tuyệt đối/))
  it('mint trùng port instance', () => {
    expect(validateSettings(s(), [inst({ port: 8950 })])).toContain('Port 8950 của mint trùng với Captcha-01')
  })
  it('mint không có profile', () => {
    expect(validateSettings(s({ mint: { ...mint, profiles: ' , ' } }), []).join()).toMatch(/ít nhất 1 profile/)
  })
  it('mint extraEnv ghi đè FM_PORT', () => {
    expect(validateSettings(s({ mint: { ...mint, extraEnv: { FM_PORT: '1' } } }), [])).toContain('Biến "FM_PORT" do app quản lý, không được ghi đè')
  })
})

describe('validateTunnel', () => {
  const t = { enabled: true, tunnelId: 'abc', credentialsFile: 'C:\\c.json', protocol: 'http2' as const }
  it('cần ít nhất 1 instance có hostname', () => {
    expect(validateTunnel(t, [inst()])).toEqual(['Chưa có instance nào có hostname'])
    expect(validateTunnel(t, [inst({ hostname: 'a.example.com' })])).toEqual([])
  })
  it('thiếu tunnel ID / credentials', () => {
    expect(validateTunnel({ ...t, tunnelId: '', credentialsFile: '' }, [inst({ hostname: 'a.b' })])).toHaveLength(2)
  })
})

describe('validateInstance — proxy', () => {
  const px = (o: Partial<Instance['proxy']>): Instance['proxy'] => ({ mode: 'static', server: '1.2.3.4:8080', apiUrl: '', type: 'http', ...o })
  it('proxy tĩnh / API hợp lệ', () => {
    expect(validateInstance(inst({ proxy: px({}) }), [], mint)).toEqual([])
    expect(validateInstance(inst({ proxy: px({ mode: 'api', server: '', apiUrl: 'https://proxyxoay.shop/api/get.php?key=k' }) }), [], mint)).toEqual([])
  })
  it('proxy none bỏ qua giá trị rác trong server/apiUrl', () => {
    expect(validateInstance(inst({ proxy: px({ mode: 'none', server: 'rác', apiUrl: 'rác' }) }), [], mint)).toEqual([])
  })
  it('địa chỉ tĩnh sai / SOCKS có user:pass / trống; HTTP có user:pass hợp lệ', () => {
    expect(validateInstance(inst({ proxy: px({ server: '203.0.113.5:22673:user1:pass1' }) }), [], mint)).toEqual([])
    expect(validateInstance(inst({ proxy: px({ server: 'socks5://u:p@1.2.3.4:80' }) }), [], mint).join()).toMatch(/SOCKS/)
    expect(validateInstance(inst({ proxy: px({ server: '1.2.3.4' }) }), [], mint).join()).toMatch(/host:port/)
    expect(validateInstance(inst({ proxy: px({ server: ' ' }) }), [], mint)).toContain('Chưa nhập địa chỉ proxy')
  })
  it('URL API phải http(s)', () => {
    expect(validateInstance(inst({ proxy: px({ mode: 'api', apiUrl: 'proxyxoay.shop/api' }) }), [], mint)).toContain('URL API proxy phải dạng http(s)://…')
    expect(validateInstance(inst({ proxy: px({ mode: 'api', apiUrl: 'ftp://x/y' }) }), [], mint)).toContain('URL API proxy phải dạng http(s)://…')
  })
  it('relay vượt 65535', () => {
    expect(validateInstance(inst({ cdpPort: 60000, proxy: px({}) }), [], mint).join()).toMatch(/= 70000 > 65535/)
  })
  it('relay trùng port của instance khác / mint, và ngược lại', () => {
    const other = inst({ id: '02', name: 'Captcha-02', port: 29284, cdpPort: 19384, profileDir: 'p2', dbPath: 'd2.db' })
    expect(validateInstance(inst({ proxy: px({}) }), [other], mint)).toContain('Port 29284 (relay proxy) đã được dùng bởi Captcha-02')
    // instance mới trùng relay của instance cũ đang bật proxy
    const withProxy = inst({ id: '03', name: 'Captcha-03', cdpPort: 18950, profileDir: 'p3', dbPath: 'd3.db', proxy: px({}) })
    expect(validateInstance(inst({ port: 28950 }), [withProxy], mint)).toContain('Port 28950 đã được dùng bởi Captcha-03')
    // relay trùng port mint
    expect(validateInstance(inst({ cdpPort: 9950, proxy: px({}) }), [], mint).join()).toMatch(/Mint-service/)
  })
  it('validateSettings: mint trùng relay của instance có proxy', () => {
    const s: Settings = { dataDir: 'D:/FlowCaptchaData', browserPath: '', cloudflaredPath: '', startAllOnLaunch: false, mint, tunnel: { enabled: false, tunnelId: '', credentialsFile: '', protocol: 'http2' } }
    expect(validateSettings(s, [inst({ cdpPort: 9950, proxy: px({}) })])).toContain('Port 19950 của mint trùng với Captcha-01')
    expect(validateSettings(s, [inst({ cdpPort: 9950 })])).toEqual([])
  })
})
