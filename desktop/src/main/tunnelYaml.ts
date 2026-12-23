import type { Instance, TunnelSettings } from '../shared/types'

const q = (s: string): string => `'${s.replace(/'/g, "''")}'`

export function buildTunnelYaml(t: TunnelSettings, instances: Instance[]): string {
  const lines = [
    `tunnel: ${q(t.tunnelId)}`,
    `credentials-file: ${q(t.credentialsFile)}`,
    `protocol: ${t.protocol}`,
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
  ]
  for (const i of instances) {
    if (i.hostname) lines.push(`  - hostname: ${i.hostname}`, `    service: http://localhost:${i.port}`)
  }
  lines.push('  - service: http_status:404', '')
  return lines.join('\n')
}
