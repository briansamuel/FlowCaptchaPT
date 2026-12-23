import { describe, expect, it } from 'vitest'
import { browserCandidates, cloudflaredCandidates, resolveTool } from '../src/main/detect'

const env = { ProgramFiles: 'C:\\Program Files', 'ProgramFiles(x86)': 'C:\\Program Files (x86)', LOCALAPPDATA: 'C:\\Users\\u\\AppData\\Local', PATH: 'C:\\bin;D:\\tools' }

describe('detect', () => {
  it('Chrome trước, Edge sau', () => {
    const c = browserCandidates(env)
    expect(c[0]).toBe('C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe')
    expect(c).toContain('C:\\Users\\u\\AppData\\Local\\Google\\Chrome\\Application\\chrome.exe')
    expect(c[c.length - 1]).toMatch(/msedge\.exe$/)
  })
  it('cloudflared: Program Files (x86), Program Files, rồi PATH', () => {
    expect(cloudflaredCandidates(env)).toEqual([
      'C:\\Program Files (x86)\\cloudflared\\cloudflared.exe',
      'C:\\Program Files\\cloudflared\\cloudflared.exe',
      'C:\\bin\\cloudflared.exe',
      'D:\\tools\\cloudflared.exe',
    ])
  })
  it('resolveTool: đường dẫn cấu hình phải tồn tại; rỗng → ứng viên đầu tiên tồn tại', () => {
    const exists = (p: string) => p === 'B' || p === 'X'
    expect(resolveTool('X', ['A', 'B'], exists)).toBe('X')
    expect(resolveTool('Y', ['A', 'B'], exists)).toBe('')
    expect(resolveTool('', ['A', 'B'], exists)).toBe('B')
    expect(resolveTool('', ['A'], exists)).toBe('')
  })
})
