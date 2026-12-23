import { beforeEach, describe, expect, it } from 'vitest'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { LogTail, appendNote, rotateIfLarge } from '../src/main/logs'

let dir: string
let file: string
beforeEach(() => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'fcm-logs-'))
  file = path.join(dir, 'logs', 'a.log')
})
const append = (data: string | Buffer) => { fs.mkdirSync(path.dirname(file), { recursive: true }); fs.appendFileSync(file, data) }

describe('LogTail', () => {
  it('file chưa có → rỗng; đọc dòng mới, giữ dòng dở tới khi có xuống dòng', () => {
    const t = new LogTail(file)
    expect(t.poll()).toEqual([])
    append('a\nb')
    expect(t.poll()).toEqual(['a'])
    append('c\r\nd\n')
    expect(t.poll()).toEqual(['bc', 'd'])
    expect(t.lines()).toEqual(['a', 'bc', 'd'])
  })
  it('CRLF bị cắt giữa hai lần đọc', () => {
    const t = new LogTail(file)
    append('x\r')
    expect(t.poll()).toEqual([])
    append('\ny\n')
    expect(t.poll()).toEqual(['x', 'y'])
  })
  it('ký tự UTF-8 nhiều byte bị cắt giữa hai lần đọc', () => {
    const t = new LogTail(file)
    const buf = Buffer.from('Tiếng Việt\n', 'utf8')
    const cut = buf.indexOf(Buffer.from('ế')) + 1
    append(buf.subarray(0, cut))
    expect(t.poll()).toEqual([])
    append(buf.subarray(cut))
    expect(t.poll()).toEqual(['Tiếng Việt'])
  })
  it('nạp sẵn 200 dòng cuối của file có sẵn, poll chỉ trả dòng mới', () => {
    append(Array.from({ length: 300 }, (_, i) => `l${i}`).join('\n') + '\n')
    const t = new LogTail(file)
    expect(t.lines()).toHaveLength(200)
    expect(t.lines()[0]).toBe('l100')
    expect(t.poll()).toEqual([])
    append('new\n')
    expect(t.poll()).toEqual(['new'])
  })
  it('file bị cắt ngắn / xoay vòng → đọc lại từ đầu', () => {
    const t = new LogTail(file)
    append('aaaa\nbbbb\n')
    t.poll()
    fs.writeFileSync(file, 'z\n')
    expect(t.poll()).toEqual(['z'])
  })
  it('giới hạn số dòng trong bộ nhớ; tail; clear', () => {
    const t = new LogTail(file, 3)
    append('1\n2\n3\n4\n5\n')
    t.poll()
    expect(t.lines()).toEqual(['3', '4', '5'])
    expect(t.tail(2)).toEqual(['4', '5'])
    t.clear()
    expect(t.lines()).toEqual([])
  })
  it('dòng dở quá 8KB bị đẩy ra thành một dòng', () => {
    const t = new LogTail(file)
    append('x'.repeat(9000))
    expect(t.poll()).toEqual(['x'.repeat(9000)])
  })
})

describe('appendNote / rotateIfLarge', () => {
  it('appendNote tạo thư mục và thêm dòng', () => {
    appendNote(file, 'hello')
    appendNote(file, 'world')
    expect(fs.readFileSync(file, 'utf8')).toBe('hello\nworld\n')
  })
  it('rotateIfLarge đổi tên thành .1 khi vượt ngưỡng, đè bản .1 cũ', () => {
    append('0123456789')
    fs.writeFileSync(file + '.1', 'old')
    rotateIfLarge(file, 5)
    expect(fs.existsSync(file)).toBe(false)
    expect(fs.readFileSync(file + '.1', 'utf8')).toBe('0123456789')
  })
  it('rotateIfLarge không làm gì khi nhỏ hơn ngưỡng hoặc chưa có file', () => {
    rotateIfLarge(file, 5)
    append('012')
    rotateIfLarge(file, 5)
    expect(fs.readFileSync(file, 'utf8')).toBe('012')
  })
})
