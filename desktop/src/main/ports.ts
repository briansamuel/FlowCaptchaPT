import { execFile } from 'node:child_process'

// Socket LISTEN có foreign address 0.0.0.0:0 hoặc [::]:0 — không dựa vào chữ "LISTENING" (bị dịch theo ngôn ngữ Windows).
const LISTEN_RE = /^\s*TCP\s+(\S+):(\d+)\s+(?:0\.0\.0\.0:0|\[::\]:0)\s+\S+\s+(\d+)\s*$/i

export function parseNetstat(out: string): Map<number, number> {
  const m = new Map<number, number>()
  for (const line of out.split(/\r?\n/)) {
    const r = LISTEN_RE.exec(line)
    if (!r) continue
    const port = Number(r[2])
    if (!m.has(port)) m.set(port, Number(r[3]))
  }
  return m
}

/** port → PID của mọi socket TCP đang LISTEN. Lỗi → map rỗng. */
export function listeningPorts(): Promise<Map<number, number>> {
  return new Promise(resolve => {
    execFile('netstat', ['-ano'], { windowsHide: true, maxBuffer: 16 * 1024 * 1024 }, (err, stdout) => {
      resolve(err ? new Map() : parseNetstat(stdout))
    })
  })
}
