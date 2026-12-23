import { describe, expect, it } from 'vitest'
import type { Instance, MintSettings } from '../src/shared/types'
import { suggestInstance } from '../src/main/allocate'

const mint: MintSettings = {
  enabled: false, port: 8950, profiles: 'mint-chrome-01,mint-chrome-02', headless: false,
  clearIntervalMin: 10, baseCdpPort: 19950, extraEnv: {},
}
const inst = (id: string, port: number, cdpPort: number): Instance => ({
  id, name: `Captcha-${id}`, port, cdpPort, profileDir: `chrome-profile-${id}`,
  dbPath: `data/flowcaptcha_${id}.db`, hostname: '', clearDataInterval: 1, useMint: false, autoStart: true, proxy: { mode: 'none', server: '', apiUrl: '', type: 'http' }, extraEnv: {},
})

describe('suggestInstance', () => {
  it('danh sách rỗng → 01 / 8899 / 19284', () => {
    expect(suggestInstance([], mint)).toEqual({
      id: '01', name: 'Captcha-01', port: 8899, cdpPort: 19284, profileDir: 'chrome-profile-01',
      dbPath: 'data/flowcaptcha_01.db', hostname: '', clearDataInterval: 1, useMint: false, autoStart: true, proxy: { mode: 'none', server: '', apiUrl: '', type: 'http' }, extraEnv: {},
    })
  })
  it('có sẵn 01, 02 → 03 / 8901 / 19484', () => {
    const s = suggestInstance([inst('01', 8899, 19284), inst('02', 8900, 19384)], mint)
    expect([s.id, s.port, s.cdpPort, s.profileDir]).toEqual(['03', 8901, 19484, 'chrome-profile-03'])
  })
  it('lấp port trống nhỏ nhất, CDP = max + 100', () => {
    const s = suggestInstance([inst('01', 8899, 19284), inst('03', 8901, 19484)], mint)
    expect([s.id, s.port, s.cdpPort]).toEqual(['04', 8900, 19584])
  })
  it('bỏ qua port mint và port đã là CDP của instance khác', () => {
    const s = suggestInstance([inst('01', 8949, 8951)], { ...mint, port: 8899 })
    expect(s.port).toBe(8900)
    expect(s.cdpPort).toBe(9051)
  })
  it('ID không phải số không làm hỏng việc đánh số', () => {
    expect(suggestInstance([inst('abc', 8899, 19284)], mint).id).toBe('01')
  })
})
