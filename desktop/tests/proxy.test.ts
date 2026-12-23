import { describe, expect, it } from 'vitest'
import { describeProxy, parseProxy, parseProxyServer, proxyHasAuth, relayPort, relayProxyServer } from '../src/shared/proxy'
import type { InstanceProxy } from '../src/shared/types'

const proxy = (o: Partial<InstanceProxy>): InstanceProxy => ({ mode: 'static', server: '', apiUrl: '', type: 'http', ...o })

describe('parseProxyServer (giống parse_proxy của backend)', () => {
  it('thêm scheme mặc định, giữ scheme ghi sẵn, nhận đuôi "::" của proxyxoay', () => {
    expect(parseProxyServer('1.2.3.4:8080', 'http')).toBe('http://1.2.3.4:8080')
    expect(parseProxyServer(' 1.2.3.4:1080 ', 'socks5')).toBe('socks5://1.2.3.4:1080')
    expect(parseProxyServer('SOCKS5://1.2.3.4:1080', 'http')).toBe('socks5://1.2.3.4:1080')
    expect(parseProxyServer('1.2.3.4:8080::', 'http')).toBe('http://1.2.3.4:8080')
  })
  it('proxy HTTP có user:pass: tách auth (relay gửi mật khẩu); SOCKS có user:pass thì từ chối', () => {
    expect(parseProxy('203.0.113.5:22673:proxyuser:proxypass', 'http')).toEqual({ server: 'http://203.0.113.5:22673', auth: 'proxyuser:proxypass' })
    expect(parseProxy('http://u:p@1.2.3.4:8080', 'http')).toEqual({ server: 'http://1.2.3.4:8080', auth: 'u:p' })
    expect(parseProxy('1.2.3.4:8080', 'http')).toEqual({ server: 'http://1.2.3.4:8080', auth: null })
    expect(parseProxyServer('1.2.3.4:8080:user:pass', 'http')).toBe('http://1.2.3.4:8080')
    expect(() => parseProxy('socks5://u:p@1.2.3.4:1080', 'http')).toThrow(/SOCKS/)
    expect(() => parseProxy('1.2.3.4:8080:user:pass', 'socks5')).toThrow(/SOCKS/)
    expect(() => parseProxy('1.2.3.4:8080:onlyuser', 'http')).toThrow(/host:port:user:pass/)
  })
  it('proxyHasAuth và describeProxy không lộ mật khẩu', () => {
    const p = proxy({ server: '1.2.3.4:8080:user1:s3cret' })
    expect(proxyHasAuth(p)).toBe(true)
    expect(proxyHasAuth(proxy({ server: '1.2.3.4:8080' }))).toBe(false)
    expect(describeProxy(p)).toBe('http://1.2.3.4:8080 · user user1')
    expect(describeProxy(p)).not.toContain('s3cret')
  })
  it('từ chối scheme lạ và địa chỉ sai', () => {
    expect(() => parseProxyServer('https://1.2.3.4:443', 'http')).toThrow(/không hỗ trợ/)
    expect(() => parseProxyServer('1.2.3.4', 'http')).toThrow(/host:port/)
    expect(() => parseProxyServer('1.2.3.4:abc', 'http')).toThrow(/host:port/)
    expect(() => parseProxyServer('1.2.3.4:70000', 'http')).toThrow(/host:port/)
  })
})

describe('relay', () => {
  it('port = CDP + 10000; scheme theo upstream', () => {
    expect(relayPort({ cdpPort: 19422 })).toBe(29422)
    expect(relayProxyServer({ cdpPort: 19422, proxy: proxy({ server: 'socks5://1.2.3.4:1080' }) })).toBe('socks5://127.0.0.1:29422')
    expect(relayProxyServer({ cdpPort: 19422, proxy: proxy({ mode: 'api', type: 'socks5' }) })).toBe('socks5://127.0.0.1:29422')
  })
})

describe('describeProxy', () => {
  it('không bao giờ in key trong URL API', () => {
    const d = describeProxy(proxy({ mode: 'api', apiUrl: 'https://proxyxoay.shop/api/get.php?key=SECRET123&nhamang=random' }))
    expect(d).toBe('API xoay · proxyxoay.shop · http')
    expect(d).not.toContain('SECRET123')
    expect(describeProxy(proxy({ mode: 'api', apiUrl: 'rác?key=SECRET123' }))).not.toContain('SECRET123')
  })
})
