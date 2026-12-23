import { execFile, spawn, type ChildProcess } from 'node:child_process'
import { EventEmitter } from 'node:events'
import fs from 'node:fs'
import path from 'node:path'
import type { ProcStatus } from '../shared/types'
import { LogTail, appendNote, rotateIfLarge } from './logs'

export interface ProcSpec {
  key: string
  command: string
  args: string[]
  cwd: string
  env: Record<string, string>
  logFile: string
  needsHealth: boolean
}

export interface PmOptions {
  kill?: (pid: number) => Promise<void>
  isAlive?: (pid: number) => boolean
  nameOf?: (pid: number) => Promise<string | null>
  pidFile?: string | null
  maxLogBytes?: number
}

interface PidRecord {
  pid: number
  image: string
  startedAt: number
}

interface Entry {
  status: ProcStatus
  child?: ChildProcess
  tail?: LogTail
  exited?: Promise<void>
  /** Tên image của process external nhận lại từ pids.json; undefined = external phát hiện qua port. */
  image?: string
}

const ACTIVE = new Set(['starting', 'running', 'stopping'])
const sleep = (ms: number) => new Promise<void>(r => setTimeout(r, ms))
const hhmmss = () => new Date().toTimeString().slice(0, 8)

export function killTree(pid: number): Promise<void> {
  return new Promise(resolve => {
    if (process.platform === 'win32') {
      execFile('taskkill', ['/PID', String(pid), '/T', '/F'], { windowsHide: true }, () => resolve())
    } else {
      try { process.kill(pid, 'SIGKILL') } catch { /* đã chết */ }
      resolve()
    }
  })
}

export function isAlive(pid: number): boolean {
  try {
    process.kill(pid, 0)
    return true
  } catch (e) {
    return (e as NodeJS.ErrnoException).code === 'EPERM'
  }
}

/** Tên image của PID (vd "flowcaptcha-backend.exe"), null nếu không có. */
export function imageName(pid: number): Promise<string | null> {
  return new Promise(resolve => {
    execFile('tasklist', ['/FI', `PID eq ${pid}`, '/FO', 'CSV', '/NH'], { windowsHide: true }, (err, out) => {
      if (err) return resolve(null)
      const m = /^"([^"]+)","(\d+)"/m.exec(out)
      resolve(m && Number(m[2]) === pid ? m[1] : null)
    })
  })
}

export class ProcessManager extends EventEmitter {
  private entries = new Map<string, Entry>()
  private readonly kill: (pid: number) => Promise<void>
  private readonly alive: (pid: number) => boolean
  private readonly nameOf: (pid: number) => Promise<string | null>
  private readonly pidFile: string | null
  private readonly maxLogBytes: number

  constructor(o: PmOptions = {}) {
    super()
    this.kill = o.kill ?? killTree
    this.alive = o.isAlive ?? isAlive
    this.nameOf = o.nameOf ?? imageName
    this.pidFile = o.pidFile ?? null
    this.maxLogBytes = o.maxLogBytes ?? 10 * 1024 * 1024
  }

  private entry(key: string): Entry {
    let e = this.entries.get(key)
    if (!e) {
      e = { status: { key, state: 'stopped' } }
      this.entries.set(key, e)
    }
    return e
  }

  status(key: string): ProcStatus {
    return { ...this.entry(key).status }
  }

  isActive(key: string): boolean {
    return ACTIVE.has(this.entry(key).status.state)
  }

  /** Key đang chạy (do app hoặc external). */
  runningKeys(): string[] {
    return [...this.entries].filter(([, e]) => ACTIVE.has(e.status.state) || e.status.state === 'external').map(([k]) => k)
  }

  patch(key: string, p: Partial<ProcStatus>): void {
    const e = this.entry(key)
    const next: ProcStatus = { ...e.status, ...p, key }
    if (JSON.stringify(next) === JSON.stringify(e.status)) return
    e.status = next
    this.emit('status', { ...next })
  }

  attachLog(key: string, file: string): void {
    const e = this.entry(key)
    if (e.tail?.file !== file) e.tail = new LogTail(file)
  }

  logs(key: string): string[] {
    return this.entry(key).tail?.lines() ?? []
  }

  logPath(key: string): string | null {
    return this.entry(key).tail?.file ?? null
  }

  clearLogs(key: string): void {
    this.entry(key).tail?.clear()
  }

  note(key: string, line: string): void {
    const f = this.entry(key).tail?.file
    if (f) appendNote(f, `[manager ${hhmmss()}] ${line}`)
  }

  pollLogs(): void {
    for (const [key, e] of this.entries) {
      const lines = e.tail?.poll() ?? []
      if (lines.length) this.emit('log', key, lines)
    }
  }

  start(spec: ProcSpec): void {
    const { key } = spec
    const e = this.entry(key)
    if (this.isActive(key) || e.status.state === 'external') throw new Error('Process đang chạy')
    fs.mkdirSync(path.dirname(spec.logFile), { recursive: true })
    rotateIfLarge(spec.logFile, this.maxLogBytes)
    this.attachLog(key, spec.logFile)
    this.note(key, `Start: ${spec.command} ${spec.args.join(' ')}`)

    // detached: process sống độc lập với app; stdout/stderr ghi thẳng vào file log
    const fd = fs.openSync(spec.logFile, 'a')
    let child: ChildProcess
    try {
      child = spawn(spec.command, spec.args, {
        cwd: spec.cwd, env: spec.env, detached: true, windowsHide: true, stdio: ['ignore', fd, fd],
      })
    } finally {
      fs.closeSync(fd)
    }
    e.child = child
    e.image = undefined
    this.patch(key, {
      state: spec.needsHealth ? 'starting' : 'running', pid: child.pid, startedAt: Date.now(),
      lastLines: undefined, message: undefined, unhealthy: false,
    })
    if (child.pid) this.writePid(key, { pid: child.pid, image: path.basename(spec.command).toLowerCase(), startedAt: Date.now() })

    let resolveExit!: () => void
    e.exited = new Promise<void>(r => (resolveExit = r))
    let done = false
    const finish = (code: number | null, msg: string) => {
      if (done) return
      done = true
      resolveExit()
      if (e.child !== child) return // đã bị tách ra khi stop quá hạn
      e.child = undefined
      this.removePid(key)
      this.note(key, msg)
      this.pollLogs()
      const stopping = e.status.state === 'stopping'
      if (stopping || code === 0) {
        this.patch(key, { state: 'stopped', pid: undefined, startedAt: undefined, unhealthy: false, message: stopping ? undefined : msg })
      } else {
        this.patch(key, { state: 'crashed', pid: undefined, startedAt: undefined, unhealthy: false, message: msg, lastLines: e.tail?.tail(20) })
      }
    }
    child.on('error', err => finish(null, `Lỗi khởi động: ${err.message}`))
    child.on('exit', (code, signal) => finish(code, `Đã thoát (code=${code ?? '-'}${signal ? `, signal=${signal}` : ''})`))
  }

  /**
   * Dừng process. Với external: kiểm tra lại ngay trước khi kill (PID có thể đã bị Windows cấp cho
   * process khác) — image phải khớp (nếu biết) và `stillOwner(pid)` (vd PID vẫn nghe port) phải đúng.
   */
  async stop(key: string, stillOwner?: (pid: number) => Promise<boolean>): Promise<void> {
    const e = this.entry(key)
    const child = e.child
    if (child?.pid) {
      this.patch(key, { state: 'stopping' })
      await this.kill(child.pid)
      await Promise.race([e.exited, sleep(10_000)])
      if (e.child === child) {
        e.child = undefined
        this.removePid(key)
        this.patch(key, { state: 'stopped', pid: undefined, startedAt: undefined, message: 'Không xác nhận được process đã thoát sau 10s' })
      }
      return
    }
    if (e.status.state === 'external' && e.status.pid) {
      const pid = e.status.pid
      this.patch(key, { state: 'stopping' })
      if (!(await this.isSameProcess(e, pid)) || (stillOwner && !(await stillOwner(pid)))) {
        e.image = undefined
        this.removePid(key)
        this.note(key, `PID ${pid} không còn là process cũ — không kill`)
        this.patch(key, { state: 'stopped', pid: undefined, startedAt: undefined })
        return
      }
      await this.kill(pid)
      for (let i = 0; i < 50 && this.alive(pid); i++) await sleep(200)
      e.image = undefined
      this.removePid(key)
      this.note(key, `Đã dừng process ngoài PID ${pid}`)
      this.patch(key, { state: 'stopped', pid: undefined, startedAt: undefined })
    }
  }

  /** PID còn sống và (nếu biết image) vẫn đúng chương trình đã ghi nhận. */
  private async isSameProcess(e: Entry, pid: number): Promise<boolean> {
    if (!this.alive(pid)) return false
    if (!e.image) return true
    return (await this.nameOf(pid))?.toLowerCase() === e.image
  }

  /**
   * Đánh dấu process không do phiên này spawn (phát hiện qua port).
   * pid undefined (port hết nghe) → external phát hiện qua port chuyển stopped; external nhận lại từ
   * pids.json (có image) giữ nguyên nếu PID còn sống — `reconcile` kiểm tra tiếp image.
   */
  setExternal(key: string, pid: number | undefined): void {
    const e = this.entry(key)
    if (e.child || ACTIVE.has(e.status.state)) return
    if (pid) {
      if (e.status.state !== 'external' || e.status.pid !== pid) {
        e.image = undefined
        this.patch(key, { state: 'external', pid, startedAt: undefined, message: undefined, lastLines: undefined })
      }
      return
    }
    if (e.status.state === 'external' && !(e.image && e.status.pid && this.alive(e.status.pid))) {
      e.image = undefined
      this.patch(key, { state: 'stopped', pid: undefined })
    }
  }

  /** External mà PID đã chết hoặc image đã đổi → stopped (không kill gì). */
  async reconcile(key: string): Promise<void> {
    const e = this.entry(key)
    const pid = e.status.pid
    if (e.child || e.status.state !== 'external' || !pid) return
    if (await this.isSameProcess(e, pid)) return
    if (this.entry(key).status.state !== 'external') return // đổi trong lúc chờ tasklist
    e.image = undefined
    this.removePid(key)
    this.patch(key, { state: 'stopped', pid: undefined, startedAt: undefined })
  }

  /** Nhận lại process từ phiên app trước (pids.json), chỉ khi PID sống và tên image khớp. */
  async adopt(nameOf: (pid: number) => Promise<string | null> = this.nameOf): Promise<void> {
    const recs = this.readPids()
    for (const [key, rec] of Object.entries(recs)) {
      const ok = this.alive(rec.pid) && (await nameOf(rec.pid))?.toLowerCase() === rec.image
      if (ok) {
        this.entry(key).image = rec.image
        this.patch(key, { state: 'external', pid: rec.pid, startedAt: rec.startedAt })
      } else delete recs[key]
    }
    this.writePids(recs)
  }

  /** Bản ghi hợp lệ: pid nguyên dương, image là chuỗi không rỗng. Bản ghi hỏng bị bỏ. */
  private readPids(): Record<string, PidRecord> {
    if (!this.pidFile) return {}
    let v: unknown
    try {
      v = JSON.parse(fs.readFileSync(this.pidFile, 'utf8'))
    } catch {
      return {}
    }
    if (!v || typeof v !== 'object' || Array.isArray(v)) return {}
    const out: Record<string, PidRecord> = {}
    for (const [k, r] of Object.entries(v as Record<string, unknown>)) {
      const rec = r as Partial<PidRecord> | null
      if (rec && typeof rec === 'object' && Number.isInteger(rec.pid) && (rec.pid as number) > 0 && typeof rec.image === 'string' && rec.image) {
        out[k] = { pid: rec.pid as number, image: rec.image.toLowerCase(), startedAt: Number(rec.startedAt) || 0 }
      }
    }
    return out
  }

  private writePids(p: Record<string, PidRecord>): void {
    if (!this.pidFile) return
    fs.mkdirSync(path.dirname(this.pidFile), { recursive: true })
    fs.writeFileSync(this.pidFile, JSON.stringify(p, null, 2), 'utf8')
  }

  private writePid(key: string, rec: PidRecord): void {
    const p = this.readPids()
    p[key] = rec
    this.writePids(p)
  }

  private removePid(key: string): void {
    const p = this.readPids()
    if (key in p) {
      delete p[key]
      this.writePids(p)
    }
  }
}
