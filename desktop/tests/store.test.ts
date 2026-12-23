import { beforeEach, describe, expect, it } from 'vitest'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { DEFAULT_SETTINGS, Store } from '../src/main/store'

let dir: string
beforeEach(() => { dir = fs.mkdtempSync(path.join(os.tmpdir(), 'fcm-store-')) })

describe('Store', () => {
  it('chưa có file → mặc định', () => {
    const s = new Store(dir)
    expect(s.loadSettings()).toEqual(DEFAULT_SETTINGS)
    expect(s.loadInstances()).toEqual([])
  })
  it('lưu rồi đọc lại; tạo thư mục nếu chưa có', () => {
    const s = new Store(path.join(dir, 'a', 'b'))
    s.saveSettings({ ...DEFAULT_SETTINGS, dataDir: 'D:\\X' })
    expect(s.loadSettings().dataDir).toBe('D:\\X')
  })
  it('merge mặc định cho field thiếu (kể cả mint/tunnel lồng nhau)', () => {
    fs.writeFileSync(path.join(dir, 'settings.json'), JSON.stringify({ dataDir: 'D:\\Y', mint: { port: 9000 } }))
    const s = new Store(dir).loadSettings()
    expect(s.dataDir).toBe('D:\\Y')
    expect(s.mint.port).toBe(9000)
    expect(s.mint.profiles).toBe(DEFAULT_SETTINGS.mint.profiles)
    expect(s.tunnel).toEqual(DEFAULT_SETTINGS.tunnel)
  })
  it('JSON hỏng → mặc định và giữ bản .broken', () => {
    fs.writeFileSync(path.join(dir, 'instances.json'), '[{"id": "01",')
    expect(new Store(dir).loadInstances()).toEqual([])
    expect(fs.readFileSync(path.join(dir, 'instances.json.broken'), 'utf8')).toBe('[{"id": "01",')
  })
  it('chuẩn hoá instance thiếu field', () => {
    fs.writeFileSync(path.join(dir, 'instances.json'), JSON.stringify([{ id: '01', port: '8899', cdpPort: 19284, extraEnv: { FC_A: 1 } }]))
    expect(new Store(dir).loadInstances()[0]).toEqual({
      id: '01', name: '01', port: 8899, cdpPort: 19284, profileDir: '', dbPath: '', hostname: '',
      clearDataInterval: 1, useMint: false, autoStart: true,
      proxy: { mode: 'none', server: '', apiUrl: '', type: 'http' }, extraEnv: { FC_A: '1' },
    })
  })
  it('proxy đặt qua extraEnv (bản cũ) → chuyển sang trường proxy, xoá khỏi extraEnv', () => {
    fs.writeFileSync(path.join(dir, 'instances.json'), JSON.stringify([
      { id: '01', extraEnv: { FC_PROXY: ' 1.2.3.4:1080 ', FC_PROXY_TYPE: 'SOCKS5', FC_PROXY_LOCAL_PORT: '30000', FC_KEY_RETRY_COUNT: '5' } },
      { id: '02', extraEnv: { FC_PROXY_API_URL: 'https://proxyxoay.shop/api/get.php?key=k' } },
    ]))
    const [a, b] = new Store(dir).loadInstances()
    expect(a.proxy).toEqual({ mode: 'static', server: '1.2.3.4:1080', apiUrl: '', type: 'socks5' })
    expect(a.extraEnv).toEqual({ FC_KEY_RETRY_COUNT: '5' })
    expect(b.proxy).toEqual({ mode: 'api', server: '', apiUrl: 'https://proxyxoay.shop/api/get.php?key=k', type: 'http' })
    expect(b.extraEnv).toEqual({})
  })
  it('trường proxy có sẵn được giữ; mode lạ → none; key FC_PROXY sót trong extraEnv bị bỏ', () => {
    fs.writeFileSync(path.join(dir, 'instances.json'), JSON.stringify([
      { id: '01', proxy: { mode: 'api', apiUrl: 'https://x/y', type: 'socks5' }, extraEnv: { FC_PROXY: '9.9.9.9:1' } },
      { id: '02', proxy: { mode: 'vpn', server: '1.2.3.4:80' } },
    ]))
    const [a, b] = new Store(dir).loadInstances()
    expect(a.proxy).toEqual({ mode: 'api', server: '', apiUrl: 'https://x/y', type: 'socks5' })
    expect(a.extraEnv).toEqual({})
    expect(b.proxy.mode).toBe('none')
    expect(b.proxy.server).toBe('1.2.3.4:80')
  })
  it('instances.json không phải mảng → []', () => {
    fs.writeFileSync(path.join(dir, 'instances.json'), '{"a":1}')
    expect(new Store(dir).loadInstances()).toEqual([])
  })
})
