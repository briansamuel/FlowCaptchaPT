import fs from 'node:fs'
import path from 'node:path'
import { StringDecoder } from 'node:string_decoder'

const SEED_BYTES = 64 * 1024
const SEED_LINES = 200
const READ_CAP = 1024 * 1024
const MAX_PARTIAL = 8192

function readBytes(file: string, start: number, len: number): Buffer {
  const fd = fs.openSync(file, 'r')
  try {
    const buf = Buffer.alloc(len)
    const n = fs.readSync(fd, buf, 0, len, start)
    return buf.subarray(0, n)
  } finally {
    fs.closeSync(fd)
  }
}

/** Đọc dần một file log do process con ghi vào. */
export class LogTail {
  private buf: string[] = []
  private partial = ''
  private offset = 0
  private decoder = new StringDecoder('utf8')

  constructor(readonly file: string, private readonly maxLines = 2000) {
    this.seed()
  }

  private seed(): void {
    let size: number
    try {
      size = fs.statSync(this.file).size
    } catch {
      return
    }
    const start = Math.max(0, size - SEED_BYTES)
    const lines = readBytes(this.file, start, size - start).toString('utf8').split(/\r?\n/)
    if (start > 0) lines.shift() // dòng đầu có thể bị cắt
    if (lines[lines.length - 1] === '') lines.pop()
    this.buf = lines.slice(-SEED_LINES)
    this.offset = size
  }

  /** Đọc phần mới của file, trả các dòng hoàn chỉnh mới. */
  poll(): string[] {
    let size: number
    try {
      size = fs.statSync(this.file).size
    } catch {
      return []
    }
    if (size < this.offset) {
      this.offset = 0
      this.partial = ''
      this.decoder = new StringDecoder('utf8')
    }
    if (size === this.offset) return []
    const chunk = readBytes(this.file, this.offset, Math.min(size - this.offset, READ_CAP))
    this.offset += chunk.length
    const parts = (this.partial + this.decoder.write(chunk)).split(/\r?\n/)
    this.partial = parts.pop() ?? ''
    if (this.partial.length > MAX_PARTIAL) {
      parts.push(this.partial)
      this.partial = ''
    }
    if (parts.length) {
      for (const p of parts) this.buf.push(p)
      if (this.buf.length > this.maxLines) this.buf.splice(0, this.buf.length - this.maxLines)
    }
    return parts
  }

  lines(): string[] {
    return [...this.buf]
  }

  tail(n: number): string[] {
    return this.buf.slice(-n)
  }

  clear(): void {
    this.buf = []
  }
}

export function appendNote(file: string, line: string): void {
  fs.mkdirSync(path.dirname(file), { recursive: true })
  fs.appendFileSync(file, line + '\n', 'utf8')
}

/** Gọi trước khi Start (process con chưa giữ file). */
export function rotateIfLarge(file: string, maxBytes: number): void {
  try {
    if (fs.statSync(file).size <= maxBytes) return
    fs.rmSync(file + '.1', { force: true })
    fs.renameSync(file, file + '.1')
  } catch {
    /* chưa có file hoặc đang bị giữ → bỏ qua */
  }
}
