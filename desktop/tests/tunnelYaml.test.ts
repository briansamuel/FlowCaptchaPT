import { describe, expect, it } from 'vitest'
import type { Instance } from '../src/shared/types'
import { buildTunnelYaml } from '../src/main/tunnelYaml'

const inst = (id: string, port: number, hostname: string): Instance => ({
  id, name: id, port, cdpPort: port + 10000, profileDir: `p${id}`, dbPath: `d${id}.db`, hostname,
  clearDataInterval: 1, useMint: false, autoStart: true, proxy: { mode: 'none', server: '', apiUrl: '', type: 'http' }, extraEnv: {},
})

describe('buildTunnelYaml', () => {
  it('sinh đúng cấu trúc, chỉ instance có hostname, rule 404 cuối', () => {
    const yml = buildTunnelYaml(
      { enabled: true, tunnelId: '8a5e-uuid', credentialsFile: "C:\\Users\\Brian\\.cloudflared\\it's.json", protocol: 'http2' },
      [inst('07', 8905, 'captcha07.autosdvn.top'), inst('08', 8906, ''), inst('09', 8907, 'captcha09.autosdvn.top')],
    )
    expect(yml).toBe([
      "tunnel: '8a5e-uuid'",
      "credentials-file: 'C:\\Users\\Brian\\.cloudflared\\it''s.json'",
      'protocol: http2',
      'edge-ip-version: "4"',
      '',
      'originRequest:',
      '  connectTimeout: 30s',
      '  tlsTimeout: 15s',
      '  tcpKeepAlive: 30s',
      '  noHappyEyeballs: false',
      '  keepAliveConnections: 100',
      '  keepAliveTimeout: 90s',
      '',
      'ingress:',
      '  - hostname: captcha07.autosdvn.top',
      '    service: http://localhost:8905',
      '  - hostname: captcha09.autosdvn.top',
      '    service: http://localhost:8907',
      '  - service: http_status:404',
      '',
    ].join('\n'))
  })
})
