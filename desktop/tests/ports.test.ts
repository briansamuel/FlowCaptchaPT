import { describe, expect, it } from 'vitest'
import { listeningPorts, parseNetstat } from '../src/main/ports'
import net from 'node:net'

const SAMPLE = [
  '',
  'Active Connections',
  '',
  '  Proto  Local Address          Foreign Address        State           PID',
  '  TCP    0.0.0.0:8899           0.0.0.0:0              LISTENING       1234',
  '  TCP    127.0.0.1:8950         0.0.0.0:0              ABHÖREN         2222',
  '  TCP    127.0.0.1:52000        127.0.0.1:8899         ESTABLISHED     999',
  '  TCP    [::]:8900              [::]:0                 LISTENING       4321',
  '  TCP    [::1]:19284            [::]:0                 LISTENING       5555',
  '  UDP    0.0.0.0:5353           *:*                                    777',
].join('\r\n')

describe('parseNetstat', () => {
  it('chỉ lấy socket LISTEN (nhận theo foreign 0.0.0.0:0 / [::]:0, không phụ thuộc ngôn ngữ)', () => {
    expect([...parseNetstat(SAMPLE)].sort()).toEqual([[19284, 5555], [8899, 1234], [8900, 4321], [8950, 2222]].sort())
  })
})

describe('listeningPorts (netstat thật)', () => {
  it('thấy port đang listen của chính test', async () => {
    const srv = net.createServer().listen(0, '127.0.0.1')
    await new Promise(r => srv.once('listening', r))
    const port = (srv.address() as net.AddressInfo).port
    const map = await listeningPorts()
    srv.close()
    expect(map.get(port)).toBe(process.pid)
  })
})
