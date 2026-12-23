import { describe, expect, it } from 'vitest'
import path from 'node:path'
import { resolveBackend } from '../src/main/paths'

describe('resolveBackend', () => {
  it('bản đóng gói → resources/backend/flowcaptcha-backend.exe', () => {
    expect(resolveBackend({ isPackaged: true, resourcesPath: 'C:\\app\\resources', repoRoot: 'X', exists: () => false }))
      .toEqual({ command: path.join('C:\\app\\resources', 'backend', 'flowcaptcha-backend.exe'), prefixArgs: [] })
  })
  it('dev có bản build → dùng exe trong backend/dist', () => {
    const built = path.join('E:\\repo', 'backend', 'dist', 'flowcaptcha-backend', 'flowcaptcha-backend.exe')
    expect(resolveBackend({ isPackaged: false, resourcesPath: '', repoRoot: 'E:\\repo', exists: p => p === built }))
      .toEqual({ command: built, prefixArgs: [] })
  })
  it('dev chưa build → python venv + run_backend.py', () => {
    expect(resolveBackend({ isPackaged: false, resourcesPath: '', repoRoot: 'E:\\repo', exists: () => false })).toEqual({
      command: path.join('E:\\repo', 'backend', 'venv', 'Scripts', 'python.exe'),
      prefixArgs: [path.join('E:\\repo', 'backend', 'run_backend.py')],
    })
  })
})
