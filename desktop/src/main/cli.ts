import { spawn } from 'node:child_process'

export interface RunResult {
  code: number | null
  /** stdout + stderr gộp theo thứ tự đến (cloudflared ghi log ra stderr). */
  output: string
  timedOut: boolean
}

export type RunFn = (command: string, args: string[], o?: { timeoutMs?: number; env?: Record<string, string> }) => Promise<RunResult>

/** Chạy lệnh tới khi thoát (hoặc quá timeout thì kill), không mở cửa sổ console. */
export const runCommand: RunFn = (command, args, o = {}) =>
  new Promise(resolve => {
    let output = ''
    let timedOut = false
    const child = spawn(command, args, { env: o.env, windowsHide: true })
    const add = (b: Buffer) => { output += b.toString('utf8') }
    child.stdout?.on('data', add)
    child.stderr?.on('data', add)
    const timer = o.timeoutMs ? setTimeout(() => { timedOut = true; child.kill() }, o.timeoutMs) : undefined
    child.on('error', e => { if (timer) clearTimeout(timer); resolve({ code: null, output: output + String(e), timedOut }) })
    child.on('close', code => { if (timer) clearTimeout(timer); resolve({ code, output, timedOut }) })
  })
