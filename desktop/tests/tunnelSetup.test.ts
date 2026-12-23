import { describe, expect, it } from 'vitest'
import { cloudflaredCandidates } from '../src/main/detect'
import { certPath, classifyRoute, defaultTunnelName, lastError, parseCreate, parseLoginUrl } from '../src/main/tunnelSetup'

// Output thật của cloudflared 2025.x (rút gọn)
const CREATE_OK = `Tunnel credentials written to C:\\Users\\MPV\\.cloudflared\\3391de20-6830-49b9-954a-ca472626d747.json. cloudflared chose this file based on where your origin certificate was found. Keep this file secret. To revoke these credentials, delete the tunnel.

Created tunnel flowcaptcha-may2 with id 3391de20-6830-49b9-954a-ca472626d747`

describe('parseCreate', () => {
  it('lấy tunnel id + file credentials', () => {
    expect(parseCreate(CREATE_OK)).toEqual({
      tunnelId: '3391de20-6830-49b9-954a-ca472626d747',
      credentialsFile: 'C:\\Users\\MPV\\.cloudflared\\3391de20-6830-49b9-954a-ca472626d747.json',
    })
  })
  it('output lỗi → null', () => {
    expect(parseCreate('failed to create tunnel: tunnel with name already exists')).toBeNull()
  })
})

describe('classifyRoute', () => {
  it('tạo mới / đã trỏ đúng / trùng bản ghi khác / lỗi', () => {
    expect(classifyRoute(0, '2026-11-13T07:00:00Z INF Added CNAME captcha13.autosdvn.top which will route to this tunnel tunnelID=3391de20')).toBe('added')
    expect(classifyRoute(0, 'INF captcha13.autosdvn.top is already configured to route to your tunnel tunnelID=3391de20')).toBe('already')
    expect(classifyRoute(1, 'Failed to add route: code: 1003, reason: Failed to create record captcha07.autosdvn.top with err An A, AAAA, or CNAME record with that host already exists.')).toBe('conflict')
    expect(classifyRoute(1, 'ERR Cannot determine default origin certificate path')).toBe('error')
  })
})

describe('login / tiện ích', () => {
  it('tìm link đăng nhập', () => {
    expect(parseLoginUrl('Please open the following URL and log in with your Cloudflare account:\n\nhttps://dash.cloudflare.com/argotunnel?aud=&callback=https%3A%2F%2Flogin.cloudflareaccess.org%2Fabc\n\nLeave cloudflared running'))
      .toBe('https://dash.cloudflare.com/argotunnel?aud=&callback=https%3A%2F%2Flogin.cloudflareaccess.org%2Fabc')
    expect(parseLoginUrl('nothing')).toBeNull()
  })
  it('cert.pem theo USERPROFILE, TUNNEL_ORIGIN_CERT ưu tiên', () => {
    expect(certPath({ USERPROFILE: 'C:\\Users\\MPV' })).toBe('C:\\Users\\MPV\\.cloudflared\\cert.pem')
    expect(certPath({ USERPROFILE: 'C:\\Users\\MPV', TUNNEL_ORIGIN_CERT: 'D:\\c.pem' })).toBe('D:\\c.pem')
  })
  it('tên tunnel mặc định theo tên máy, chỉ ký tự hợp lệ', () => {
    expect(defaultTunnelName({ COMPUTERNAME: 'DESKTOP-AB12 CD' })).toBe('flowcaptcha-desktop-ab12-cd')
    expect(defaultTunnelName({})).toBe('flowcaptcha-may')
  })
  it('lastError lấy dòng lỗi cuối, bỏ log INF', () => {
    expect(lastError('INF a\nERR boom happened\nINF b')).toBe('ERR boom happened')
  })
})

describe('cloudflaredCandidates', () => {
  it('bản cài trên máy trước, bản đóng gói sau cùng', () => {
    const c = cloudflaredCandidates({ ProgramFiles: 'C:\\PF', 'ProgramFiles(x86)': 'C:\\PF86', PATH: 'C:\\bin' }, 'C:\\App\\resources\\cloudflared\\cloudflared.exe')
    expect(c).toEqual([
      'C:\\PF86\\cloudflared\\cloudflared.exe',
      'C:\\PF\\cloudflared\\cloudflared.exe',
      'C:\\bin\\cloudflared.exe',
      'C:\\App\\resources\\cloudflared\\cloudflared.exe',
    ])
  })
})
