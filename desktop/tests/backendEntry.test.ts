import { describe, expect, it } from 'vitest'
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { cleanBaseEnv } from '../src/main/env'

// Kiểm tra run_backend.py bằng python của backend/venv (bản đóng gói dùng đúng code này).
const backend = path.resolve(__dirname, '..', '..', 'backend')
const py = path.join(backend, 'venv', 'Scripts', 'python.exe')
const hasPy = fs.existsSync(py)

function runPy(code: string) {
  const env = cleanBaseEnv(process.env)
  delete env.PYTHONIOENCODING // bản exe PyInstaller bỏ qua biến này → test phải không dựa vào nó
  delete env.PYTHONUTF8
  return spawnSync(py, ['-c', code], { cwd: backend, env, encoding: 'buffer' })
}

describe.skipIf(!hasPy)('run_backend', () => {
  it('stdout/stderr ghi UTF-8 dù console mặc định là code page khác', () => {
    const r = runPy("import run_backend, sys; run_backend.setup_process(); print('hồ sơ đăng nhập'); print('lỗi', file=sys.stderr)")
    expect(r.status).toBe(0)
    expect(r.stdout.toString('utf8').trim()).toBe('hồ sơ đăng nhập')
    expect(r.stderr.toString('utf8').trim()).toBe('lỗi')
  })
  it('subprocess con mặc định CREATE_NO_WINDOW (không bật cửa sổ console), giữ cờ có sẵn', () => {
    const code = [
      'import run_backend, subprocess, _winapi',
      'run_backend.setup_process()',
      'seen = []',
      'orig = _winapi.CreateProcess',
      'def fake(*a):',
      '    seen.append(a[5])',
      '    return orig(*a)',
      '_winapi.CreateProcess = fake',
      "subprocess.run(['cmd', '/c', 'exit 0'])",
      "subprocess.run(['cmd', '/c', 'exit 0'], creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)",
      "subprocess.run(['cmd', '/c', 'exit 0'], creationflags=subprocess.CREATE_NEW_CONSOLE)",
      'print(seen)',
    ].join('\n')
    const r = runPy(code)
    expect(r.stderr.toString('utf8')).toBe('')
    const flags = JSON.parse(r.stdout.toString('utf8').trim()) as number[]
    const NO_WINDOW = 0x08000000, NEW_GROUP = 0x00000200, NEW_CONSOLE = 0x00000010
    expect(flags[0] & NO_WINDOW).toBe(NO_WINDOW)
    expect(flags[1] & (NO_WINDOW | NEW_GROUP)).toBe(NO_WINDOW | NEW_GROUP)
    expect(flags[2] & NO_WINDOW).toBe(0) // người gọi muốn console riêng → không ép
  })
})
