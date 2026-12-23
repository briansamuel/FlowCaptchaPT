# FlowCaptcha Manager (Electron) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** App desktop Windows (Electron) quản lý instance FlowCaptchaPT, mint-service và Cloudflare Tunnel, cài được lên máy trắng nhờ đóng gói sẵn backend Python; release NSIS installer + portable.

**Architecture:** Backend Python được đóng gói bằng PyInstaller (onedir) thành `flowcaptcha-backend.exe` với 3 chế độ (`instance`, `mint`, `mint-login`). Main process Electron chứa toàn bộ logic: `Manager` điều phối, `ProcessManager` spawn process **detached** ghi log thẳng ra file, `LogTail` đọc file log; renderer React chỉ gọi `window.api` qua preload. Logic thuần (validate, cấp port, env, YAML, parse netstat) tách file riêng để test bằng vitest.

**Tech Stack:** Electron 33, electron-vite 2, Vite 5, React 18, Tailwind 3, TypeScript 5, vitest 2, electron-builder 25; Python 3.10 + PyInstaller 6.

**Spec:** `docs/superpowers/specs/2026-10-01-electron-instance-manager-design.md`

## Global Constraints

- Chỉ Windows x64. Node 20 trên máy build (hiện có v20.19.4). Python: `backend/venv` (3.10.11).
- **Không sửa gì trong `backend/app/`.** Backend chỉ thêm `backend/run_backend.py` và `backend/flowcaptcha-backend.spec`.
- Env do app quản lý — instance: `FC_BASE_DIR, FC_PORT, FC_DB_PATH, FC_CHROME_PROFILE_DIR, FC_BASE_CDP_PORT, FC_BROWSER_PATH, FC_CLEAR_DATA_INTERVAL, FC_MINT_SERVICE_URL`; mint: `FM_BASE_DIR, FM_PORT, FM_PROFILES, FM_HEADLESS, FM_CLEAR_INTERVAL_MIN, FM_BROWSER_PATH, FM_BASE_CDP_PORT`. Env hệ thống bắt đầu bằng `FC_`/`FM_` bị xoá trước khi gán.
- Cấu hình app: `%APPDATA%\FlowCaptchaManager\config\{settings.json, instances.json, pids.json}`. Thư mục dữ liệu mặc định: `%APPDATA%\FlowCaptchaManager\data`.
- Gợi ý instance mới: danh sách rỗng → id `01`, port `8899`, CDP `19284`; CDP bước `+100`; profile `chrome-profile-<id>`; DB `data/flowcaptcha_<id>.db`. **Không** có chức năng nhập hàng loạt.
- Mint mặc định: port `8950`, profiles `mint-chrome-01:headed,mint-chrome-02:headless`, CDP gốc `19950`, clear `10` phút.
- Process con spawn `detached: true`, stdout/stderr → file `dataDir/logs/<key>.log` (`inst-<id>.log`, `mint.log`, `mint-login.log`, `tunnel.log`). Xoay vòng lúc Start khi > 10MB → `.1`.
- Health poll `/api/health` (mint: `/health`) timeout 3s, mỗi 5s (1s khi có process `starting`); 3 lần fail → `unhealthy`. `/api/flow/v3/captcha/status` chỉ gọi khi bấm nút, timeout 60s.
- Giao diện tiếng Việt. `appId: top.autosdvn.flowcaptcha-manager`, `productName: FlowCaptcha Manager`.
- Artifacts: `desktop/release/FlowCaptcha Manager Setup <ver>.exe`, `desktop/release/FlowCaptcha Manager <ver> Portable.exe`.
- Chỉ commit khi người dùng yêu cầu — các bước "Commit" dưới đây chỉ `git add` để gom thay đổi theo task; tạo commit khi được cho phép.

## Review Focus

1. **`instances.json` / `settings.json` hỏng** (sửa tay sai cú pháp) → app vẫn mở được với mặc định và giữ bản `*.broken` để không mất dữ liệu khi lưu đè. Test: Task 4.
2. **PID trong `pids.json` bị tái sử dụng sau reboot** → không được nhận nhầm process khác là `external` (và Stop sẽ kill nhầm). Test: Task 6 (`adopt` với image không khớp).
3. **Log có tiếng Việt / CRLF bị cắt giữa hai lần đọc** → không ra ký tự rác, không mất dòng. Test: Task 5.
4. **Sửa port/ID/profile/DB của instance đang chạy** → phải bị từ chối (nếu không, health poll và Stop sẽ trỏ sai port). Test: Task 7.
5. **Thiếu backend exe hoặc Chrome trên máy mới** → báo lỗi rõ, không crash, không treo trạng thái `starting`. Test: Task 7.

---

## File Structure

```
backend/run_backend.py                 entry PyInstaller: instance | mint | mint-login
backend/flowcaptcha-backend.spec       PyInstaller onedir
desktop/
  package.json, electron.vite.config.ts, vitest.config.ts, tsconfig.node.json, tsconfig.web.json,
  tailwind.config.cjs, electron-builder.yml
  build/icon.png                       sinh bằng scripts/make-icon.mjs
  scripts/build-backend.ps1            build backend bằng PyInstaller
  scripts/smoke-backend.ps1            smoke test exe backend
  scripts/make-icon.mjs                sinh icon PNG 256x256
  src/shared/types.ts                  kiểu dữ liệu + hợp đồng IPC (Api)
  src/main/validate.ts                 validate instance / settings / tunnel
  src/main/allocate.ts                 gợi ý instance mới
  src/main/env.ts                      dựng env cho process con
  src/main/detect.ts                   dò Chrome/Edge, cloudflared
  src/main/paths.ts                    chọn lệnh backend (packaged / dev)
  src/main/ports.ts                    parse netstat → port → PID
  src/main/tunnelYaml.ts               sinh cloudflared.yml
  src/main/store.ts                    đọc/ghi settings.json, instances.json
  src/main/logs.ts                     LogTail, appendNote, rotateIfLarge
  src/main/procman.ts                  ProcessManager: spawn/stop/adopt/pids.json
  src/main/health.ts                   getJson (fetch có timeout)
  src/main/chrome.ts                   tham số Chrome + launch detached
  src/main/manager.ts                  điều phối toàn bộ
  src/main/ipc.ts                      ipcMain handlers + event forward
  src/main/index.ts                    window, tray, quit, single-instance
  src/preload/index.ts                 contextBridge → window.api
  src/renderer/index.html, main.tsx, index.css, env.d.ts, api.ts, App.tsx, useAppState.ts, format.ts
  src/renderer/components/{Toast,StatusBadge,Field,KeyValueEditor,LogPanel,InstanceForm,Modal}.tsx
  src/renderer/pages/{InstancesPage,MintPage,TunnelPage,SettingsPage,SetupScreen}.tsx
  tests/*.test.ts, tests/fixtures/fake-backend.cjs
```

---

### Task 1: Backend entry + PyInstaller build + smoke test

**Files:**
- Create: `backend/run_backend.py`
- Create: `backend/flowcaptcha-backend.spec`
- Create: `desktop/scripts/build-backend.ps1`
- Create: `desktop/scripts/smoke-backend.ps1`
- Modify: `.gitignore` (thêm cuối file)

**Interfaces:**
- Produces: `backend/dist/flowcaptcha-backend/flowcaptcha-backend.exe` với CLI `instance --port N [--host H]`, `mint [--port N] [--host H]`, `mint-login <slot>`. Task 7/8 dùng đúng các tham số này.

- [ ] **Step 1: Viết `backend/run_backend.py`**

```python
"""Entry point cho ban dong goi (PyInstaller) — FlowCaptcha Manager goi exe nay.

    flowcaptcha-backend instance --port 8899
    flowcaptcha-backend mint --port 8950
    flowcaptcha-backend mint-login 1

Cau hinh van qua env FC_* / FM_* nhu khi chay uvicorn tu source.
"""
import argparse
import sys


def main() -> None:
    p = argparse.ArgumentParser(prog="flowcaptcha-backend")
    sub = p.add_subparsers(dest="mode", required=True)
    pi = sub.add_parser("instance", help="API instance (app.main)")
    pi.add_argument("--host", default="0.0.0.0")
    pi.add_argument("--port", type=int, required=True)
    pm = sub.add_parser("mint", help="Mint service (app.mint_service.main)")
    pm.add_argument("--host", default="127.0.0.1")
    pm.add_argument("--port", type=int, default=8950)
    pl = sub.add_parser("mint-login", help="Mo profile mint de dang nhap Flow")
    pl.add_argument("slot", type=int)
    a = p.parse_args()

    if a.mode == "mint-login":
        from app.mint_service import login
        sys.argv = [sys.argv[0], str(a.slot)]
        login.main()
        return

    import uvicorn
    if a.mode == "instance":
        from app.main import app
    else:
        from app.mint_service.main import app
    uvicorn.run(app, host=a.host, port=a.port)


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Viết `backend/flowcaptcha-backend.spec`**

```python
# -*- mode: python ; coding: utf-8 -*-
# Build: venv\Scripts\python.exe -m PyInstaller flowcaptcha-backend.spec --noconfirm --clean
from PyInstaller.utils.hooks import collect_submodules

hidden = (
    collect_submodules("app")
    + collect_submodules("uvicorn")
    + ["aiosqlite", "sqlalchemy.dialects.sqlite.aiosqlite"]
)

a = Analysis(
    ["run_backend.py"],
    pathex=["."],
    datas=[("frontend", "frontend")],
    hiddenimports=hidden,
    # playwright chi dung o endpoint legacy /api/captcha (import luoi) — bo de giam ~100MB
    excludes=["playwright", "tkinter"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="flowcaptcha-backend",
    console=True,
)
coll = COLLECT(exe, a.binaries, a.datas, name="flowcaptcha-backend")
```

- [ ] **Step 3: Viết `desktop/scripts/build-backend.ps1`**

```powershell
# Build backend Python thanh backend/dist/flowcaptcha-backend/ (PyInstaller onedir).
$ErrorActionPreference = "Stop"
$root    = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$backend = Join-Path $root "backend"
$py      = Join-Path $backend "venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "Khong thay $py — tao venv backend truoc" }

& $py -m PyInstaller --version *> $null
if ($LASTEXITCODE -ne 0) {
  & $py -m pip install "pyinstaller>=6,<7"
  if ($LASTEXITCODE -ne 0) { throw "pip install pyinstaller that bai" }
}

Push-Location $backend
try {
  & $py -m PyInstaller flowcaptcha-backend.spec --noconfirm --clean
  if ($LASTEXITCODE -ne 0) { throw "PyInstaller that bai" }
} finally { Pop-Location }

$exe = Join-Path $backend "dist\flowcaptcha-backend\flowcaptcha-backend.exe"
if (-not (Test-Path $exe)) { throw "Khong thay $exe sau khi build" }
Write-Host "OK: $exe"
```

- [ ] **Step 4: Viết `desktop/scripts/smoke-backend.ps1`**

```powershell
# Smoke test exe backend: chay instance voi FC_BASE_DIR tam, kiem tra /api/health, /ui/, DB.
param(
  [string]$Exe = (Join-Path $PSScriptRoot "..\..\backend\dist\flowcaptcha-backend\flowcaptcha-backend.exe"),
  [int]$Port = 8999
)
$ErrorActionPreference = "Stop"
$tmp = Join-Path $env:TEMP "fcm-smoke-$Port"
if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
New-Item -ItemType Directory $tmp | Out-Null

$env:FC_BASE_DIR = $tmp
$env:FC_PORT = "$Port"
$env:FC_DB_PATH = "data/smoke.db"
$env:FC_CHROME_PROFILE_DIR = "chrome-profile-smoke"
$env:FC_BASE_CDP_PORT = "$($Port + 20000)"

$p = Start-Process -PassThru -WindowStyle Hidden -FilePath $Exe -ArgumentList "instance","--port","$Port" `
  -WorkingDirectory $tmp -RedirectStandardOutput "$tmp\out.log" -RedirectStandardError "$tmp\err.log"
try {
  $ok = $false
  for ($i = 0; $i -lt 60; $i++) {
    try {
      $h = Invoke-RestMethod "http://127.0.0.1:$Port/api/health" -TimeoutSec 2
      if ($h.status -eq "ok") { $ok = $true; break }
    } catch { }
    if ($p.HasExited) { break }
    Start-Sleep -Milliseconds 1000
  }
  if (-not $ok) { Get-Content "$tmp\err.log" -Tail 40; throw "FAIL: /api/health khong tra ok" }
  Write-Host "health: ok (version $($h.version))"

  $ui = Invoke-WebRequest -UseBasicParsing "http://127.0.0.1:$Port/ui/" -TimeoutSec 5
  if ($ui.StatusCode -ne 200) { throw "FAIL: /ui/ tra $($ui.StatusCode)" }
  Write-Host "ui: 200"

  if (-not (Test-Path "$tmp\data\smoke.db")) { throw "FAIL: DB khong duoc tao trong FC_BASE_DIR" }
  Write-Host "db: $tmp\data\smoke.db"
  Write-Host "SMOKE OK"
} finally {
  if (-not $p.HasExited) { & taskkill /PID $p.Id /T /F | Out-Null }
}
```

- [ ] **Step 5: Thêm vào cuối `.gitignore`**

```gitignore

# Desktop app (Electron) + backend build
desktop/node_modules/
desktop/out/
desktop/release/
backend/dist/
backend/build/
```

- [ ] **Step 6: Chạy thử từ source trước khi build**

Run (PowerShell): `cd backend; .\venv\Scripts\python.exe run_backend.py --help; .\venv\Scripts\python.exe run_backend.py instance --help`
Expected: in ra usage có `{instance,mint,mint-login}` và `--port PORT`.

- [ ] **Step 7: Build backend**

Run: `powershell -ExecutionPolicy Bypass -File desktop\scripts\build-backend.ps1`
Expected: dòng cuối `OK: ...\backend\dist\flowcaptcha-backend\flowcaptcha-backend.exe`.

- [ ] **Step 8: Smoke test exe**

Run: `powershell -ExecutionPolicy Bypass -File desktop\scripts\smoke-backend.ps1`
Expected: `health: ok`, `ui: 200`, `db: ...smoke.db`, `SMOKE OK`. Nếu lỗi `ModuleNotFoundError: X` trong `err.log` → thêm `"X"` vào `hiddenimports` trong spec, build lại.

- [ ] **Step 9: Gom thay đổi**

```bash
git add backend/run_backend.py backend/flowcaptcha-backend.spec desktop/scripts/build-backend.ps1 desktop/scripts/smoke-backend.ps1 .gitignore
```

---

### Task 2: Scaffold desktop + shared types + validate + allocate

**Files:**
- Create: `desktop/package.json`, `desktop/electron.vite.config.ts`, `desktop/vitest.config.ts`, `desktop/tsconfig.node.json`, `desktop/tsconfig.web.json`, `desktop/tailwind.config.cjs`
- Create: `desktop/src/shared/types.ts`, `desktop/src/main/validate.ts`, `desktop/src/main/allocate.ts`
- Create (tạm, Task 9/10 thay): `desktop/src/main/index.ts`, `desktop/src/preload/index.ts`, `desktop/src/renderer/index.html`, `desktop/src/renderer/main.tsx`, `desktop/src/renderer/index.css`
- Test: `desktop/tests/validate.test.ts`, `desktop/tests/allocate.test.ts`

**Interfaces:**
- Produces (`src/shared/types.ts`): `Instance`, `MintSettings`, `TunnelSettings`, `Settings`, `ProcState`, `ProcStatus`, `AppState`, `Result<T>`, `Api`, `instKey(id)`, `MANAGED_INSTANCE_KEYS`, `MANAGED_MINT_KEYS`.
- Produces (`validate.ts`): `mintSlotCount(m)`, `mintProfileNames(m)`, `mintPorts(m): number[]`, `isSafeRelPath(p)`, `validateEnvMap(env, managed): string[]`, `validateInstance(inst, others, mint): string[]`, `validateSettings(s, instances): string[]`, `validateTunnel(t, instances): string[]`.
- Produces (`allocate.ts`): `suggestInstance(existing: Instance[], mint: MintSettings): Instance`.

- [ ] **Step 1: `desktop/package.json`**

```json
{
  "name": "flowcaptcha-manager",
  "productName": "FlowCaptcha Manager",
  "version": "1.0.0",
  "description": "Quản lý instance FlowCaptchaPT",
  "author": "dinhvanvu94",
  "private": true,
  "main": "./out/main/index.js",
  "scripts": {
    "dev": "electron-vite dev",
    "build": "electron-vite build",
    "typecheck": "tsc --noEmit -p tsconfig.node.json && tsc --noEmit -p tsconfig.web.json",
    "test": "vitest run",
    "icon": "node scripts/make-icon.mjs",
    "build:backend": "powershell -ExecutionPolicy Bypass -File scripts/build-backend.ps1",
    "dist": "npm run typecheck && npm run build && electron-builder --win --x64",
    "release": "npm run build:backend && npm run dist"
  },
  "devDependencies": {
    "@types/node": "^20.16.0",
    "@types/react": "^18.3.5",
    "@types/react-dom": "^18.3.0",
    "@vitejs/plugin-react": "^4.3.3",
    "autoprefixer": "^10.4.20",
    "electron": "^33.2.0",
    "electron-builder": "^25.1.8",
    "electron-vite": "^2.3.0",
    "postcss": "^8.4.47",
    "react": "^18.3.1",
    "react-dom": "^18.3.1",
    "tailwindcss": "^3.4.14",
    "typescript": "^5.6.3",
    "vite": "^5.4.10",
    "vitest": "^2.1.4"
  }
}
```

(Tất cả là devDependencies: renderer/main được Vite bundle, nên asar chỉ chứa `out/` + `package.json`.)

- [ ] **Step 2: Config build/test/TS**

`desktop/electron.vite.config.ts`:

```ts
import { resolve } from 'node:path'
import { defineConfig, externalizeDepsPlugin } from 'electron-vite'
import react from '@vitejs/plugin-react'
import tailwind from 'tailwindcss'
import autoprefixer from 'autoprefixer'

export default defineConfig({
  main: { plugins: [externalizeDepsPlugin()] },
  preload: { plugins: [externalizeDepsPlugin()] },
  renderer: {
    plugins: [react()],
    css: { postcss: { plugins: [tailwind(resolve(__dirname, 'tailwind.config.cjs')), autoprefixer()] } },
  },
})
```

`desktop/vitest.config.ts`:

```ts
import { defineConfig } from 'vitest/config'

export default defineConfig({
  test: { environment: 'node', include: ['tests/**/*.test.ts'], testTimeout: 30000 },
})
```

`desktop/tsconfig.node.json`:

```json
{
  "compilerOptions": {
    "target": "ES2022",
    "module": "ESNext",
    "moduleResolution": "Bundler",
    "strict": true,
    "esModuleInterop": true,
    "skipLibCheck": true,
    "types": ["node"],
    "noEmit": true
  },
  "include": ["src/main/**/*", "src/preload/**/*", "src/shared/**/*", "tests/**/*", "electron.vite.config.ts", "vitest.config.ts"]
}
```

`desktop/tsconfig.web.json`:

```json
{
  "compilerOptions": {
    "target": "ES2022",
    "module": "ESNext",
    "moduleResolution": "Bundler",
    "jsx": "react-jsx",
    "lib": ["ES2022", "DOM", "DOM.Iterable"],
    "strict": true,
    "skipLibCheck": true,
    "noEmit": true
  },
  "include": ["src/renderer/**/*", "src/shared/**/*"]
}
```

`desktop/tailwind.config.cjs`:

```js
const path = require('node:path')

module.exports = {
  content: [path.join(__dirname, 'src/renderer/**/*.{html,ts,tsx}')],
  theme: { extend: {} },
  plugins: [],
}
```

- [ ] **Step 3: Entry tạm để build chạy được**

`desktop/src/main/index.ts`:

```ts
import { app, BrowserWindow } from 'electron'
import path from 'node:path'

app.whenReady().then(() => {
  const win = new BrowserWindow({ width: 1000, height: 700, webPreferences: { preload: path.join(__dirname, '../preload/index.js') } })
  if (process.env.ELECTRON_RENDERER_URL) win.loadURL(process.env.ELECTRON_RENDERER_URL)
  else win.loadFile(path.join(__dirname, '../renderer/index.html'))
})
```

`desktop/src/preload/index.ts`:

```ts
export {}
```

`desktop/src/renderer/index.html`:

```html
<!doctype html>
<html lang="vi">
  <head>
    <meta charset="UTF-8" />
    <meta http-equiv="Content-Security-Policy" content="default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:" />
    <title>FlowCaptcha Manager</title>
  </head>
  <body class="bg-slate-950 text-slate-100">
    <div id="root"></div>
    <script type="module" src="./main.tsx"></script>
  </body>
</html>
```

`desktop/src/renderer/main.tsx`:

```tsx
import { createRoot } from 'react-dom/client'
import './index.css'

createRoot(document.getElementById('root')!).render(<div className="p-8">FlowCaptcha Manager</div>)
```

`desktop/src/renderer/index.css`:

```css
@tailwind base;
@tailwind components;
@tailwind utilities;
```

- [ ] **Step 4: Cài dependency**

Run: `cd desktop; npm install`
Expected: tạo `node_modules/`, `package-lock.json`, không lỗi (cảnh báo deprecated bỏ qua).

- [ ] **Step 5: `desktop/src/shared/types.ts`**

```ts
export interface Instance {
  id: string
  name: string
  port: number
  cdpPort: number
  profileDir: string
  dbPath: string
  hostname: string
  clearDataInterval: number
  useMint: boolean
  autoStart: boolean
  extraEnv: Record<string, string>
}

export interface MintSettings {
  enabled: boolean
  port: number
  profiles: string
  headless: boolean
  clearIntervalMin: number
  baseCdpPort: number
  extraEnv: Record<string, string>
}

export interface TunnelSettings {
  enabled: boolean
  tunnelId: string
  credentialsFile: string
  protocol: 'http2' | 'quic'
}

export interface Settings {
  dataDir: string
  browserPath: string
  cloudflaredPath: string
  startAllOnLaunch: boolean
  mint: MintSettings
  tunnel: TunnelSettings
}

export type ProcState = 'stopped' | 'starting' | 'running' | 'stopping' | 'crashed' | 'external'

export interface ProcStatus {
  key: string // "inst:<id>" | "mint" | "mint-login" | "tunnel"
  state: ProcState
  pid?: number
  startedAt?: number
  lastLines?: string[]
  unhealthy?: boolean
  chromeOpen?: boolean
  message?: string
}

export interface AppState {
  settings: Settings
  instances: Instance[]
  statuses: Record<string, ProcStatus>
  version: string
  needsSetup: boolean
  defaultDataDir: string
  detected: { browserPath: string; cloudflaredPath: string; backend: string; backendFound: boolean }
}

export interface Result<T = void> {
  ok: boolean
  errors?: string[]
  value?: T
}

export const instKey = (id: string): string => `inst:${id}`

export const MANAGED_INSTANCE_KEYS = [
  'FC_BASE_DIR', 'FC_PORT', 'FC_DB_PATH', 'FC_CHROME_PROFILE_DIR', 'FC_BASE_CDP_PORT',
  'FC_BROWSER_PATH', 'FC_CLEAR_DATA_INTERVAL', 'FC_MINT_SERVICE_URL',
] as const

export const MANAGED_MINT_KEYS = [
  'FM_BASE_DIR', 'FM_PORT', 'FM_PROFILES', 'FM_HEADLESS', 'FM_CLEAR_INTERVAL_MIN',
  'FM_BROWSER_PATH', 'FM_BASE_CDP_PORT',
] as const

export interface Api {
  getState(): Promise<AppState>
  suggestInstance(): Promise<Instance>
  saveInstance(inst: Instance, originalId: string | null): Promise<Result>
  deleteInstance(id: string): Promise<Result>
  startInstance(id: string): Promise<Result>
  stopInstance(id: string): Promise<Result>
  restartInstance(id: string): Promise<Result>
  openChrome(id: string, login: boolean): Promise<Result>
  checkReady(id: string): Promise<Result<unknown>>
  openUi(id: string): Promise<Result>
  startAll(): Promise<Result>
  stopAll(): Promise<Result>
  startMint(): Promise<Result>
  stopMint(): Promise<Result>
  mintLogin(slot: number): Promise<Result>
  startTunnel(): Promise<Result>
  stopTunnel(): Promise<Result>
  previewTunnel(): Promise<Result<string>>
  saveSettings(s: Settings): Promise<Result>
  chooseDirectory(current: string): Promise<string | null>
  chooseFile(current: string): Promise<string | null>
  getLogs(key: string): Promise<string[]>
  clearLogs(key: string): Promise<void>
  openLogFile(key: string): Promise<void>
  onStatus(cb: (s: ProcStatus) => void): () => void
  onLog(cb: (key: string, lines: string[]) => void): () => void
  onStateChanged(cb: () => void): () => void
}
```

- [ ] **Step 6: Viết test validate (fail)**

`desktop/tests/validate.test.ts`:

```ts
import { describe, expect, it } from 'vitest'
import type { Instance, MintSettings, Settings } from '../src/shared/types'
import { isSafeRelPath, mintPorts, validateInstance, validateSettings, validateTunnel } from '../src/main/validate'

const mint: MintSettings = {
  enabled: false, port: 8950, profiles: 'mint-chrome-01:headed,mint-chrome-02:headless',
  headless: false, clearIntervalMin: 10, baseCdpPort: 19950, extraEnv: {},
}

const inst = (o: Partial<Instance> = {}): Instance => ({
  id: '01', name: 'Captcha-01', port: 8899, cdpPort: 19284, profileDir: 'chrome-profile-01',
  dbPath: 'data/flowcaptcha_01.db', hostname: '', clearDataInterval: 1, useMint: false,
  autoStart: true, extraEnv: {}, ...o,
})

describe('mintPorts', () => {
  it('gồm port HTTP và dải CDP theo số slot', () => {
    expect(mintPorts(mint)).toEqual([8950, 19950, 19951])
  })
})

describe('isSafeRelPath', () => {
  it.each(['chrome-profile-01', 'data/flowcaptcha.db', 'data\\x.db'])('chấp nhận %s', p => {
    expect(isSafeRelPath(p)).toBe(true)
  })
  it.each(['', '../x', 'a/../b', 'C:\\x', '/abs', '\\abs', 'a//b', ' a'])('từ chối %s', p => {
    expect(isSafeRelPath(p)).toBe(false)
  })
})

describe('validateInstance', () => {
  it('instance hợp lệ → không lỗi', () => {
    expect(validateInstance(inst(), [], mint)).toEqual([])
  })
  it('trùng ID / port / CDP / profile / DB / hostname với instance khác', () => {
    const other = inst({ name: 'Khác', hostname: 'a.example.com' })
    const errs = validateInstance(inst({ hostname: 'A.example.com' }), [other], mint)
    expect(errs.join('\n')).toMatch(/ID "01" đã tồn tại/)
    expect(errs.join('\n')).toMatch(/Port 8899 đã được dùng bởi Khác/)
    expect(errs.join('\n')).toMatch(/Port 19284 đã được dùng bởi Khác/)
    expect(errs.join('\n')).toMatch(/profile/i)
    expect(errs.join('\n')).toMatch(/DB/)
    expect(errs.join('\n')).toMatch(/Hostname/)
  })
  it('port trùng port của mint-service hoặc dải CDP mint', () => {
    const errs = validateInstance(inst({ port: 8950, cdpPort: 19951 }), [], mint)
    expect(errs).toContain('Port 8950 đã được dùng bởi Mint-service')
    expect(errs).toContain('Port 19951 đã được dùng bởi Mint-service')
  })
  it('profile trùng profile mint', () => {
    expect(validateInstance(inst({ profileDir: 'mint-chrome-01' }), [], mint).join()).toMatch(/mint/i)
  })
  it('port ngoài khoảng, port = CDP, ID sai, đường dẫn có ..', () => {
    const errs = validateInstance(inst({ id: 'a b', port: 80, cdpPort: 80, dbPath: '../x.db' }), [], mint)
    expect(errs.length).toBeGreaterThanOrEqual(4)
  })
  it('extraEnv sai dạng hoặc ghi đè key do app quản lý', () => {
    const errs = validateInstance(inst({ extraEnv: { foo: '1', FC_PORT: '1', FC_KEY_RETRY_COUNT: '50' } }), [], mint)
    expect(errs).toEqual([
      'Biến môi trường "foo" không hợp lệ (phải dạng FC_XXX hoặc FM_XXX)',
      'Biến "FC_PORT" do app quản lý, không được ghi đè',
    ])
  })
})

describe('validateSettings', () => {
  const s = (o: Partial<Settings> = {}): Settings => ({
    dataDir: 'D:\\FlowCaptchaData', browserPath: '', cloudflaredPath: '', startAllOnLaunch: false,
    mint, tunnel: { enabled: false, tunnelId: '', credentialsFile: '', protocol: 'http2' }, ...o,
  })
  it('hợp lệ', () => expect(validateSettings(s(), [inst()])).toEqual([]))
  it('dataDir phải tuyệt đối', () => expect(validateSettings(s({ dataDir: 'data' }), []).join()).toMatch(/tuyệt đối/))
  it('mint trùng port instance', () => {
    expect(validateSettings(s(), [inst({ port: 8950 })])).toContain('Port 8950 của mint trùng với Captcha-01')
  })
  it('mint không có profile', () => {
    expect(validateSettings(s({ mint: { ...mint, profiles: ' , ' } }), []).join()).toMatch(/ít nhất 1 profile/)
  })
  it('mint extraEnv ghi đè FM_PORT', () => {
    expect(validateSettings(s({ mint: { ...mint, extraEnv: { FM_PORT: '1' } } }), [])).toContain('Biến "FM_PORT" do app quản lý, không được ghi đè')
  })
})

describe('validateTunnel', () => {
  const t = { enabled: true, tunnelId: 'abc', credentialsFile: 'C:\\c.json', protocol: 'http2' as const }
  it('cần ít nhất 1 instance có hostname', () => {
    expect(validateTunnel(t, [inst()])).toEqual(['Chưa có instance nào có hostname'])
    expect(validateTunnel(t, [inst({ hostname: 'a.example.com' })])).toEqual([])
  })
  it('thiếu tunnel ID / credentials', () => {
    expect(validateTunnel({ ...t, tunnelId: '', credentialsFile: '' }, [inst({ hostname: 'a.b' })])).toHaveLength(2)
  })
})
```

- [ ] **Step 7: Chạy test (fail)**

Run: `cd desktop; npx vitest run tests/validate.test.ts`
Expected: FAIL — `Failed to resolve import "../src/main/validate"`.

- [ ] **Step 8: `desktop/src/main/validate.ts`**

```ts
import type { Instance, MintSettings, Settings, TunnelSettings } from '../shared/types'
import { MANAGED_INSTANCE_KEYS, MANAGED_MINT_KEYS } from '../shared/types'

const ID_RE = /^[A-Za-z0-9_-]{1,32}$/
const ENV_KEY_RE = /^(FC|FM)_[A-Z0-9_]+$/
const HOST_RE = /^[a-z0-9.-]+$/i

const validPort = (n: number): boolean => Number.isInteger(n) && n >= 1024 && n <= 65535
const norm = (p: string): string => p.replace(/\\/g, '/').toLowerCase()

export function mintProfileNames(m: MintSettings): string[] {
  return m.profiles.split(',').map(s => s.trim()).filter(Boolean).map(s => s.split(':')[0].trim())
}

export function mintSlotCount(m: MintSettings): number {
  return mintProfileNames(m).length
}

/** Port mint-service chiếm: port HTTP + CDP của từng slot (baseCdpPort + i). */
export function mintPorts(m: MintSettings): number[] {
  const out = [m.port]
  for (let i = 0; i < mintSlotCount(m); i++) out.push(m.baseCdpPort + i)
  return out
}

export function isSafeRelPath(p: string): boolean {
  if (!p || p.trim() !== p) return false
  if (/^[A-Za-z]:/.test(p) || p.startsWith('/') || p.startsWith('\\')) return false
  return !p.split(/[\\/]/).some(seg => seg === '..' || seg === '')
}

export function validateEnvMap(env: Record<string, string>, managed: readonly string[]): string[] {
  const errs: string[] = []
  for (const k of Object.keys(env)) {
    if (!ENV_KEY_RE.test(k)) errs.push(`Biến môi trường "${k}" không hợp lệ (phải dạng FC_XXX hoặc FM_XXX)`)
    else if (managed.includes(k)) errs.push(`Biến "${k}" do app quản lý, không được ghi đè`)
  }
  return errs
}

/** `others` = các instance khác (đã loại bản gốc khi đang sửa). */
export function validateInstance(inst: Instance, others: Instance[], mint: MintSettings): string[] {
  const errs: string[] = []
  if (!ID_RE.test(inst.id)) errs.push('ID chỉ gồm chữ, số, "-", "_" (tối đa 32 ký tự)')
  if (!inst.name.trim()) errs.push('Tên không được để trống')
  if (!validPort(inst.port)) errs.push('Port phải trong khoảng 1024–65535')
  if (!validPort(inst.cdpPort)) errs.push('CDP port phải trong khoảng 1024–65535')
  if (inst.port === inst.cdpPort) errs.push('Port và CDP port không được trùng nhau')
  if (!isSafeRelPath(inst.profileDir)) errs.push('Thư mục profile phải là đường dẫn tương đối, không chứa ".."')
  if (!isSafeRelPath(inst.dbPath)) errs.push('Đường dẫn DB phải là đường dẫn tương đối, không chứa ".."')
  if (!Number.isFinite(inst.clearDataInterval) || inst.clearDataInterval < 0) errs.push('Chu kỳ xoá dữ liệu phải ≥ 0')
  if (inst.hostname && !HOST_RE.test(inst.hostname)) errs.push('Hostname không hợp lệ')

  if (others.some(o => o.id === inst.id)) errs.push(`ID "${inst.id}" đã tồn tại`)
  const taken = new Map<number, string>()
  for (const o of others) {
    taken.set(o.port, o.name)
    taken.set(o.cdpPort, o.name)
  }
  for (const p of mintPorts(mint)) taken.set(p, 'Mint-service')
  for (const p of [inst.port, inst.cdpPort]) {
    const who = taken.get(p)
    if (who) errs.push(`Port ${p} đã được dùng bởi ${who}`)
  }
  if (others.some(o => norm(o.profileDir) === norm(inst.profileDir))) errs.push(`Thư mục profile "${inst.profileDir}" đã được instance khác dùng`)
  if (mintProfileNames(mint).some(n => norm(n) === norm(inst.profileDir))) errs.push(`Thư mục profile "${inst.profileDir}" đang là profile của mint-service`)
  if (others.some(o => norm(o.dbPath) === norm(inst.dbPath))) errs.push(`DB "${inst.dbPath}" đã được instance khác dùng`)
  if (inst.hostname && others.some(o => o.hostname.toLowerCase() === inst.hostname.toLowerCase())) errs.push(`Hostname "${inst.hostname}" đã được instance khác dùng`)
  errs.push(...validateEnvMap(inst.extraEnv, MANAGED_INSTANCE_KEYS))
  return errs
}

export function validateSettings(s: Settings, instances: Instance[]): string[] {
  const errs: string[] = []
  if (!/^[A-Za-z]:[\\/]/.test(s.dataDir)) errs.push('Thư mục dữ liệu phải là đường dẫn tuyệt đối (vd D:\\FlowCaptchaData)')
  const m = s.mint
  if (!validPort(m.port)) errs.push('Port mint-service phải trong khoảng 1024–65535')
  if (!validPort(m.baseCdpPort)) errs.push('CDP port gốc của mint phải trong khoảng 1024–65535')
  if (mintSlotCount(m) === 0) errs.push('Mint cần ít nhất 1 profile')
  for (const name of mintProfileNames(m)) if (!isSafeRelPath(name)) errs.push(`Profile mint "${name}" không hợp lệ`)
  if (!Number.isFinite(m.clearIntervalMin) || m.clearIntervalMin < 0) errs.push('Chu kỳ xoá dữ liệu mint phải ≥ 0')
  const used = new Map<number, string>()
  for (const i of instances) {
    used.set(i.port, i.name)
    used.set(i.cdpPort, i.name)
  }
  for (const p of mintPorts(m)) {
    const who = used.get(p)
    if (who) errs.push(`Port ${p} của mint trùng với ${who}`)
  }
  errs.push(...validateEnvMap(m.extraEnv, MANAGED_MINT_KEYS))
  return errs
}

export function validateTunnel(t: TunnelSettings, instances: Instance[]): string[] {
  const errs: string[] = []
  if (!t.tunnelId.trim()) errs.push('Chưa nhập Tunnel ID')
  if (!t.credentialsFile.trim()) errs.push('Chưa chọn file credentials')
  if (!instances.some(i => i.hostname)) errs.push('Chưa có instance nào có hostname')
  return errs
}
```

- [ ] **Step 9: Chạy test validate (pass)**

Run: `npx vitest run tests/validate.test.ts`
Expected: PASS toàn bộ.

- [ ] **Step 10: Viết test allocate (fail)**

`desktop/tests/allocate.test.ts`:

```ts
import { describe, expect, it } from 'vitest'
import type { Instance, MintSettings } from '../src/shared/types'
import { suggestInstance } from '../src/main/allocate'

const mint: MintSettings = {
  enabled: false, port: 8950, profiles: 'mint-chrome-01,mint-chrome-02', headless: false,
  clearIntervalMin: 10, baseCdpPort: 19950, extraEnv: {},
}
const inst = (id: string, port: number, cdpPort: number): Instance => ({
  id, name: `Captcha-${id}`, port, cdpPort, profileDir: `chrome-profile-${id}`,
  dbPath: `data/flowcaptcha_${id}.db`, hostname: '', clearDataInterval: 1, useMint: false, autoStart: true, extraEnv: {},
})

describe('suggestInstance', () => {
  it('danh sách rỗng → 01 / 8899 / 19284', () => {
    expect(suggestInstance([], mint)).toEqual({
      id: '01', name: 'Captcha-01', port: 8899, cdpPort: 19284, profileDir: 'chrome-profile-01',
      dbPath: 'data/flowcaptcha_01.db', hostname: '', clearDataInterval: 1, useMint: false, autoStart: true, extraEnv: {},
    })
  })
  it('có sẵn 01, 02 → 03 / 8901 / 19484', () => {
    const s = suggestInstance([inst('01', 8899, 19284), inst('02', 8900, 19384)], mint)
    expect([s.id, s.port, s.cdpPort, s.profileDir]).toEqual(['03', 8901, 19484, 'chrome-profile-03'])
  })
  it('lấp port trống nhỏ nhất, CDP = max + 100', () => {
    const s = suggestInstance([inst('01', 8899, 19284), inst('03', 8901, 19484)], mint)
    expect([s.id, s.port, s.cdpPort]).toEqual(['04', 8900, 19584])
  })
  it('bỏ qua port mint và port đã là CDP của instance khác', () => {
    const s = suggestInstance([inst('01', 8949, 8951)], { ...mint, port: 8899 })
    expect(s.port).toBe(8900)
    expect(s.cdpPort).toBe(9051)
  })
  it('ID không phải số không làm hỏng việc đánh số', () => {
    expect(suggestInstance([inst('abc', 8899, 19284)], mint).id).toBe('01')
  })
})
```

- [ ] **Step 11: Chạy test (fail)** — Run: `npx vitest run tests/allocate.test.ts` — Expected: FAIL, không resolve được `allocate`.

- [ ] **Step 12: `desktop/src/main/allocate.ts`**

```ts
import type { Instance, MintSettings } from '../shared/types'
import { mintPorts } from './validate'

const BASE_PORT = 8899
const BASE_CDP = 19284
const CDP_STEP = 100

const pad = (n: number): string => String(n).padStart(2, '0')

export function suggestInstance(existing: Instance[], mint: MintSettings): Instance {
  const used = new Set<number>(mintPorts(mint))
  for (const i of existing) {
    used.add(i.port)
    used.add(i.cdpPort)
  }
  const ids = new Set(existing.map(i => i.id))
  let n = existing.reduce((mx, i) => (/^\d+$/.test(i.id) ? Math.max(mx, Number(i.id)) : mx), 0) + 1
  while (ids.has(pad(n))) n++
  const id = pad(n)

  let port = BASE_PORT
  while (used.has(port)) port++
  used.add(port)

  let cdpPort = existing.length ? Math.max(...existing.map(i => i.cdpPort)) + CDP_STEP : BASE_CDP
  while (used.has(cdpPort)) cdpPort += CDP_STEP

  return {
    id, name: `Captcha-${id}`, port, cdpPort, profileDir: `chrome-profile-${id}`,
    dbPath: `data/flowcaptcha_${id}.db`, hostname: '', clearDataInterval: 1, useMint: false,
    autoStart: true, extraEnv: {},
  }
}
```

- [ ] **Step 13: Chạy toàn bộ test + typecheck + build**

Run: `npx vitest run; npm run typecheck; npm run build`
Expected: test PASS; typecheck không lỗi; build tạo `out/main/index.js`, `out/preload/index.js`, `out/renderer/index.html`.

- [ ] **Step 14: Gom thay đổi** — `git add desktop/package.json desktop/package-lock.json desktop/*.ts desktop/*.json desktop/*.cjs desktop/src desktop/tests`

---

### Task 3: Helper thuần — env, detect, paths, ports, tunnelYaml

**Files:**
- Create: `desktop/src/main/env.ts`, `desktop/src/main/detect.ts`, `desktop/src/main/paths.ts`, `desktop/src/main/ports.ts`, `desktop/src/main/tunnelYaml.ts`
- Test: `desktop/tests/env.test.ts`, `desktop/tests/detect.test.ts`, `desktop/tests/paths.test.ts`, `desktop/tests/ports.test.ts`, `desktop/tests/tunnelYaml.test.ts`

**Interfaces:**
- Consumes: `Instance`, `Settings`, `TunnelSettings` (Task 2).
- Produces:
  - `cleanBaseEnv(base: NodeJS.ProcessEnv): Record<string,string>`
  - `buildInstanceEnv(base, inst: Instance, s: Settings, browserPath: string): Record<string,string>`
  - `buildMintEnv(base, s: Settings, browserPath: string): Record<string,string>`
  - `browserCandidates(env): string[]`, `cloudflaredCandidates(env): string[]`, `resolveTool(configured: string, candidates: string[], exists: (p)=>boolean): string`
  - `interface BackendCmd { command: string; prefixArgs: string[] }`, `resolveBackend(o: { isPackaged: boolean; resourcesPath: string; repoRoot: string; exists: (p)=>boolean }): BackendCmd`
  - `parseNetstat(out: string): Map<number, number>`, `listeningPorts(): Promise<Map<number, number>>`
  - `buildTunnelYaml(t: TunnelSettings, instances: Instance[]): string`

- [ ] **Step 1: Viết test (fail)**

`desktop/tests/env.test.ts`:

```ts
import { describe, expect, it } from 'vitest'
import type { Instance, Settings } from '../src/shared/types'
import { buildInstanceEnv, buildMintEnv, cleanBaseEnv } from '../src/main/env'

const settings: Settings = {
  dataDir: 'D:\\FC', browserPath: '', cloudflaredPath: '', startAllOnLaunch: false,
  mint: { enabled: true, port: 8950, profiles: 'mint-chrome-01:headed', headless: false, clearIntervalMin: 10, baseCdpPort: 19950, extraEnv: { FM_POOL_SIZE: '2' } },
  tunnel: { enabled: false, tunnelId: '', credentialsFile: '', protocol: 'http2' },
}
const inst: Instance = {
  id: '07', name: 'Captcha-07', port: 8905, cdpPort: 19884, profileDir: 'chrome-profile-07',
  dbPath: 'data/flowcaptcha_07.db', hostname: '', clearDataInterval: 1, useMint: false, autoStart: true,
  extraEnv: { FC_KEY_RETRY_COUNT: '50' },
}

describe('cleanBaseEnv', () => {
  it('xoá FC_/FM_ (mọi kiểu chữ), giữ biến khác, thêm PYTHONUNBUFFERED', () => {
    const env = cleanBaseEnv({ Path: 'C:\\x', FC_PORT: '1', fm_profiles: 'a', HOME: undefined })
    expect(env).toEqual({ Path: 'C:\\x', PYTHONUNBUFFERED: '1', PYTHONIOENCODING: 'utf-8' })
  })
})

describe('buildInstanceEnv', () => {
  it('gán đủ key quản lý + extraEnv, không có mint URL khi useMint=false', () => {
    const env = buildInstanceEnv({ FC_DB_PATH: 'sai.db' }, inst, settings, 'C:\\chrome.exe')
    expect(env).toMatchObject({
      FC_BASE_DIR: 'D:\\FC', FC_PORT: '8905', FC_DB_PATH: 'data/flowcaptcha_07.db',
      FC_CHROME_PROFILE_DIR: 'chrome-profile-07', FC_BASE_CDP_PORT: '19884',
      FC_CLEAR_DATA_INTERVAL: '1', FC_BROWSER_PATH: 'C:\\chrome.exe', FC_KEY_RETRY_COUNT: '50',
    })
    expect(env.FC_MINT_SERVICE_URL).toBeUndefined()
  })
  it('useMint → FC_MINT_SERVICE_URL theo port mint', () => {
    expect(buildInstanceEnv({}, { ...inst, useMint: true }, settings, '').FC_MINT_SERVICE_URL).toBe('http://127.0.0.1:8950')
  })
  it('không có browserPath → không đặt FC_BROWSER_PATH', () => {
    expect(buildInstanceEnv({}, inst, settings, '').FC_BROWSER_PATH).toBeUndefined()
  })
})

describe('buildMintEnv', () => {
  it('gán key FM_ + extraEnv', () => {
    expect(buildMintEnv({}, settings, 'C:\\chrome.exe')).toMatchObject({
      FM_BASE_DIR: 'D:\\FC', FM_PORT: '8950', FM_PROFILES: 'mint-chrome-01:headed', FM_HEADLESS: 'false',
      FM_CLEAR_INTERVAL_MIN: '10', FM_BASE_CDP_PORT: '19950', FM_BROWSER_PATH: 'C:\\chrome.exe', FM_POOL_SIZE: '2',
    })
  })
})
```

`desktop/tests/detect.test.ts`:

```ts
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
```

`desktop/tests/paths.test.ts`:

```ts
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
```

`desktop/tests/ports.test.ts`:

```ts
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
```

`desktop/tests/tunnelYaml.test.ts`:

```ts
import { describe, expect, it } from 'vitest'
import type { Instance } from '../src/shared/types'
import { buildTunnelYaml } from '../src/main/tunnelYaml'

const inst = (id: string, port: number, hostname: string): Instance => ({
  id, name: id, port, cdpPort: port + 10000, profileDir: `p${id}`, dbPath: `d${id}.db`, hostname,
  clearDataInterval: 1, useMint: false, autoStart: true, extraEnv: {},
})

describe('buildTunnelYaml', () => {
  it('sinh đúng cấu trúc, chỉ instance có hostname, rule 404 cuối', () => {
    const yml = buildTunnelYaml(
      { enabled: true, tunnelId: '8a5e-uuid', credentialsFile: "C:\\Users\\Brian\\.cloudflared\\it's.json", protocol: 'http2' },
      [inst('07', 8905, 'captcha07.autosdvn.top'), inst('08', 8906, ''), inst('09', 8907, 'captcha09.autosdvn.top')],
    )
    expect(yml).toBe([
      "tunnel: '8a5e-uuid'",
      "credentials-file: 'C:\\Users\\Brian\\.cloudflared\\it''s.json'",
      'protocol: http2',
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
      '  - hostname: captcha07.autosdvn.top',
      '    service: http://localhost:8905',
      '  - hostname: captcha09.autosdvn.top',
      '    service: http://localhost:8907',
      '  - service: http_status:404',
      '',
    ].join('\n'))
  })
})
```

- [ ] **Step 2: Chạy test (fail)** — Run: `npx vitest run tests/env.test.ts tests/detect.test.ts tests/paths.test.ts tests/ports.test.ts tests/tunnelYaml.test.ts` — Expected: FAIL, thiếu module.

- [ ] **Step 3: Cài đặt**

`desktop/src/main/env.ts`:

```ts
import type { Instance, Settings } from '../shared/types'

/** Env hệ thống trừ FC_* / FM_* (tránh lẫn cấu hình máy) + cờ để Python ghi log ngay, UTF-8. */
export function cleanBaseEnv(base: NodeJS.ProcessEnv): Record<string, string> {
  const out: Record<string, string> = {}
  for (const [k, v] of Object.entries(base)) {
    if (v === undefined || /^(FC|FM)_/i.test(k)) continue
    out[k] = v
  }
  out.PYTHONUNBUFFERED = '1'
  out.PYTHONIOENCODING = 'utf-8'
  return out
}

export function buildInstanceEnv(base: NodeJS.ProcessEnv, inst: Instance, s: Settings, browserPath: string): Record<string, string> {
  const env = { ...cleanBaseEnv(base), ...inst.extraEnv }
  env.FC_BASE_DIR = s.dataDir
  env.FC_PORT = String(inst.port)
  env.FC_DB_PATH = inst.dbPath
  env.FC_CHROME_PROFILE_DIR = inst.profileDir
  env.FC_BASE_CDP_PORT = String(inst.cdpPort)
  env.FC_CLEAR_DATA_INTERVAL = String(inst.clearDataInterval)
  if (browserPath) env.FC_BROWSER_PATH = browserPath
  if (inst.useMint) env.FC_MINT_SERVICE_URL = `http://127.0.0.1:${s.mint.port}`
  return env
}

export function buildMintEnv(base: NodeJS.ProcessEnv, s: Settings, browserPath: string): Record<string, string> {
  const m = s.mint
  const env = { ...cleanBaseEnv(base), ...m.extraEnv }
  env.FM_BASE_DIR = s.dataDir
  env.FM_PORT = String(m.port)
  env.FM_PROFILES = m.profiles
  env.FM_HEADLESS = m.headless ? 'true' : 'false'
  env.FM_CLEAR_INTERVAL_MIN = String(m.clearIntervalMin)
  env.FM_BASE_CDP_PORT = String(m.baseCdpPort)
  if (browserPath) env.FM_BROWSER_PATH = browserPath
  return env
}
```

`desktop/src/main/detect.ts`:

```ts
type Env = Record<string, string | undefined>

export function browserCandidates(env: Env): string[] {
  const pf = env['ProgramFiles'] ?? 'C:\\Program Files'
  const pf86 = env['ProgramFiles(x86)'] ?? 'C:\\Program Files (x86)'
  const local = env['LOCALAPPDATA']
  return [
    `${pf}\\Google\\Chrome\\Application\\chrome.exe`,
    `${pf86}\\Google\\Chrome\\Application\\chrome.exe`,
    ...(local ? [`${local}\\Google\\Chrome\\Application\\chrome.exe`] : []),
    `${pf86}\\Microsoft\\Edge\\Application\\msedge.exe`,
    `${pf}\\Microsoft\\Edge\\Application\\msedge.exe`,
  ]
}

export function cloudflaredCandidates(env: Env): string[] {
  const pf = env['ProgramFiles'] ?? 'C:\\Program Files'
  const pf86 = env['ProgramFiles(x86)'] ?? 'C:\\Program Files (x86)'
  const pathDirs = (env['PATH'] ?? env['Path'] ?? '').split(';').map(s => s.trim()).filter(Boolean)
  return [
    `${pf86}\\cloudflared\\cloudflared.exe`,
    `${pf}\\cloudflared\\cloudflared.exe`,
    ...pathDirs.map(d => `${d.replace(/\\$/, '')}\\cloudflared.exe`),
  ]
}

/** Đường dẫn cấu hình (phải tồn tại) hoặc ứng viên đầu tiên tồn tại; '' nếu không có. */
export function resolveTool(configured: string, candidates: string[], exists: (p: string) => boolean): string {
  if (configured) return exists(configured) ? configured : ''
  return candidates.find(exists) ?? ''
}
```

`desktop/src/main/paths.ts`:

```ts
import path from 'node:path'

export interface BackendCmd {
  command: string
  prefixArgs: string[]
}

export function resolveBackend(o: { isPackaged: boolean; resourcesPath: string; repoRoot: string; exists: (p: string) => boolean }): BackendCmd {
  if (o.isPackaged) return { command: path.join(o.resourcesPath, 'backend', 'flowcaptcha-backend.exe'), prefixArgs: [] }
  const built = path.join(o.repoRoot, 'backend', 'dist', 'flowcaptcha-backend', 'flowcaptcha-backend.exe')
  if (o.exists(built)) return { command: built, prefixArgs: [] }
  return {
    command: path.join(o.repoRoot, 'backend', 'venv', 'Scripts', 'python.exe'),
    prefixArgs: [path.join(o.repoRoot, 'backend', 'run_backend.py')],
  }
}
```

`desktop/src/main/ports.ts`:

```ts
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
```

`desktop/src/main/tunnelYaml.ts`:

```ts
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
```

- [ ] **Step 4: Chạy test (pass)** — Run: `npx vitest run` — Expected: PASS toàn bộ.

- [ ] **Step 5: Gom thay đổi** — `git add desktop/src/main desktop/tests`

---

### Task 4: Store (settings.json, instances.json)

**Files:**
- Create: `desktop/src/main/store.ts`
- Test: `desktop/tests/store.test.ts`

**Interfaces:**
- Consumes: `Settings`, `Instance`.
- Produces: `DEFAULT_SETTINGS: Settings`; `class Store { constructor(dir: string); loadSettings(): Settings; saveSettings(s: Settings): void; loadInstances(): Instance[]; saveInstances(list: Instance[]): void }`.

- [ ] **Step 1: Test (fail)**

`desktop/tests/store.test.ts`:

```ts
import { beforeEach, describe, expect, it } from 'vitest'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { DEFAULT_SETTINGS, Store } from '../src/main/store'

let dir: string
beforeEach(() => { dir = fs.mkdtempSync(path.join(os.tmpdir(), 'fcm-store-')) })

describe('Store', () => {
  it('chưa có file → mặc định', () => {
    const s = new Store(dir)
    expect(s.loadSettings()).toEqual(DEFAULT_SETTINGS)
    expect(s.loadInstances()).toEqual([])
  })
  it('lưu rồi đọc lại; tạo thư mục nếu chưa có', () => {
    const s = new Store(path.join(dir, 'a', 'b'))
    s.saveSettings({ ...DEFAULT_SETTINGS, dataDir: 'D:\\X' })
    expect(s.loadSettings().dataDir).toBe('D:\\X')
  })
  it('merge mặc định cho field thiếu (kể cả mint/tunnel lồng nhau)', () => {
    fs.writeFileSync(path.join(dir, 'settings.json'), JSON.stringify({ dataDir: 'D:\\Y', mint: { port: 9000 } }))
    const s = new Store(dir).loadSettings()
    expect(s.dataDir).toBe('D:\\Y')
    expect(s.mint.port).toBe(9000)
    expect(s.mint.profiles).toBe(DEFAULT_SETTINGS.mint.profiles)
    expect(s.tunnel).toEqual(DEFAULT_SETTINGS.tunnel)
  })
  it('JSON hỏng → mặc định và giữ bản .broken', () => {
    fs.writeFileSync(path.join(dir, 'instances.json'), '[{"id": "01",')
    expect(new Store(dir).loadInstances()).toEqual([])
    expect(fs.readFileSync(path.join(dir, 'instances.json.broken'), 'utf8')).toBe('[{"id": "01",')
  })
  it('chuẩn hoá instance thiếu field', () => {
    fs.writeFileSync(path.join(dir, 'instances.json'), JSON.stringify([{ id: '01', port: '8899', cdpPort: 19284, extraEnv: { FC_A: 1 } }]))
    expect(new Store(dir).loadInstances()[0]).toEqual({
      id: '01', name: '01', port: 8899, cdpPort: 19284, profileDir: '', dbPath: '', hostname: '',
      clearDataInterval: 1, useMint: false, autoStart: true, extraEnv: { FC_A: '1' },
    })
  })
  it('instances.json không phải mảng → []', () => {
    fs.writeFileSync(path.join(dir, 'instances.json'), '{"a":1}')
    expect(new Store(dir).loadInstances()).toEqual([])
  })
})
```

- [ ] **Step 2: Chạy (fail)** — `npx vitest run tests/store.test.ts` — FAIL, thiếu module.

- [ ] **Step 3: `desktop/src/main/store.ts`**

```ts
import fs from 'node:fs'
import path from 'node:path'
import type { Instance, Settings } from '../shared/types'

export const DEFAULT_SETTINGS: Settings = {
  dataDir: '',
  browserPath: '',
  cloudflaredPath: '',
  startAllOnLaunch: false,
  mint: {
    enabled: false, port: 8950, profiles: 'mint-chrome-01:headed,mint-chrome-02:headless',
    headless: false, clearIntervalMin: 10, baseCdpPort: 19950, extraEnv: {},
  },
  tunnel: { enabled: false, tunnelId: '', credentialsFile: '', protocol: 'http2' },
}

function strMap(v: unknown): Record<string, string> {
  if (!v || typeof v !== 'object' || Array.isArray(v)) return {}
  return Object.fromEntries(Object.entries(v as Record<string, unknown>).map(([k, x]) => [k, String(x)]))
}

function normalizeInstance(r: Record<string, unknown>): Instance {
  return {
    id: String(r.id ?? ''),
    name: String(r.name ?? r.id ?? ''),
    port: Number(r.port),
    cdpPort: Number(r.cdpPort),
    profileDir: String(r.profileDir ?? ''),
    dbPath: String(r.dbPath ?? ''),
    hostname: String(r.hostname ?? ''),
    clearDataInterval: Number(r.clearDataInterval ?? 1),
    useMint: r.useMint === true,
    autoStart: r.autoStart !== false,
    extraEnv: strMap(r.extraEnv),
  }
}

export class Store {
  constructor(private readonly dir: string) {}

  private file(name: string): string {
    return path.join(this.dir, name)
  }

  private read(name: string): unknown {
    const f = this.file(name)
    let text: string
    try {
      text = fs.readFileSync(f, 'utf8')
    } catch {
      return undefined
    }
    try {
      return JSON.parse(text)
    } catch {
      // Giữ bản hỏng để lần lưu sau không xoá mất dữ liệu người dùng
      try { fs.copyFileSync(f, f + '.broken') } catch { /* bỏ qua */ }
      return undefined
    }
  }

  private write(name: string, data: unknown): void {
    fs.mkdirSync(this.dir, { recursive: true })
    const tmp = this.file(name + '.tmp')
    fs.writeFileSync(tmp, JSON.stringify(data, null, 2), 'utf8')
    fs.renameSync(tmp, this.file(name))
  }

  loadSettings(): Settings {
    const raw = this.read('settings.json')
    const r = raw && typeof raw === 'object' && !Array.isArray(raw) ? (raw as Partial<Settings>) : {}
    return {
      ...DEFAULT_SETTINGS,
      ...r,
      mint: { ...DEFAULT_SETTINGS.mint, ...(r.mint ?? {}), extraEnv: strMap(r.mint?.extraEnv) },
      tunnel: { ...DEFAULT_SETTINGS.tunnel, ...(r.tunnel ?? {}) },
    }
  }

  saveSettings(s: Settings): void {
    this.write('settings.json', s)
  }

  loadInstances(): Instance[] {
    const raw = this.read('instances.json')
    if (!Array.isArray(raw)) return []
    return raw.filter(x => x && typeof x === 'object').map(x => normalizeInstance(x as Record<string, unknown>))
  }

  saveInstances(list: Instance[]): void {
    this.write('instances.json', list)
  }
}
```

- [ ] **Step 4: Chạy (pass)** — `npx vitest run tests/store.test.ts` — PASS.

- [ ] **Step 5: Gom thay đổi** — `git add desktop/src/main/store.ts desktop/tests/store.test.ts`

---

### Task 5: LogTail (đọc file log)

**Files:**
- Create: `desktop/src/main/logs.ts`
- Test: `desktop/tests/logs.test.ts`

**Interfaces:**
- Produces: `class LogTail { readonly file: string; constructor(file: string, maxLines?: number); poll(): string[]; lines(): string[]; tail(n: number): string[]; clear(): void }`; `appendNote(file: string, line: string): void`; `rotateIfLarge(file: string, maxBytes: number): void`.

- [ ] **Step 1: Test (fail)**

`desktop/tests/logs.test.ts`:

```ts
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
```

- [ ] **Step 2: Chạy (fail)** — `npx vitest run tests/logs.test.ts` — FAIL.

- [ ] **Step 3: `desktop/src/main/logs.ts`**

```ts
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
```

- [ ] **Step 4: Chạy (pass)** — `npx vitest run tests/logs.test.ts` — PASS.

- [ ] **Step 5: Gom thay đổi** — `git add desktop/src/main/logs.ts desktop/tests/logs.test.ts`

---

### Task 6: ProcessManager (spawn detached, stop, pids.json, adopt)

**Files:**
- Create: `desktop/src/main/procman.ts`
- Test: `desktop/tests/procman.test.ts`

**Interfaces:**
- Consumes: `ProcStatus` (Task 2), `LogTail`, `appendNote`, `rotateIfLarge` (Task 5).
- Produces:
  - `interface ProcSpec { key: string; command: string; args: string[]; cwd: string; env: Record<string,string>; logFile: string; needsHealth: boolean }`
  - `killTree(pid): Promise<void>`, `isAlive(pid): boolean`, `imageName(pid): Promise<string|null>`
  - `class ProcessManager extends EventEmitter` — events `'status' (s: ProcStatus)`, `'log' (key: string, lines: string[])`; methods `start(spec)`, `stop(key): Promise<void>`, `status(key): ProcStatus`, `isActive(key): boolean`, `setExternal(key, pid?: number)`, `patch(key, p: Partial<ProcStatus>)`, `attachLog(key, file)`, `logs(key)`, `logPath(key)`, `clearLogs(key)`, `note(key, line)`, `pollLogs()`, `adopt(nameOf?)`, `runningKeys(): string[]`.

- [ ] **Step 1: Test (fail)**

`desktop/tests/procman.test.ts`:

```ts
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { ProcessManager, isAlive, type ProcSpec } from '../src/main/procman'
import { cleanBaseEnv } from '../src/main/env'

let dir: string
let pidFile: string
const managers: ProcessManager[] = []
beforeEach(() => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'fcm-pm-'))
  pidFile = path.join(dir, 'pids.json')
})
afterEach(async () => {
  for (const m of managers.splice(0)) for (const k of m.runningKeys()) await m.stop(k)
})

const pm = () => { const m = new ProcessManager({ pidFile }); managers.push(m); return m }
const spec = (code: string, o: Partial<ProcSpec> = {}): ProcSpec => ({
  key: 'a', command: process.execPath, args: ['-e', code], cwd: dir, env: cleanBaseEnv(process.env),
  logFile: path.join(dir, 'logs', 'a.log'), needsHealth: false, ...o,
})
async function waitFor(fn: () => boolean, ms = 10000) {
  const end = Date.now() + ms
  while (Date.now() < end) { if (fn()) return; await new Promise(r => setTimeout(r, 100)) }
  throw new Error('timeout')
}
const pids = () => JSON.parse(fs.readFileSync(pidFile, 'utf8'))

describe('ProcessManager', () => {
  it('chạy, ghi log ra file, lưu pids.json, stop → stopped', async () => {
    const m = pm()
    m.start(spec("console.log('hello'); console.error('lỗi tiếng Việt'); setInterval(() => {}, 1000)"))
    expect(m.status('a').state).toBe('running')
    const pid = m.status('a').pid!
    expect(pids().a).toMatchObject({ pid, image: 'node.exe' })
    await waitFor(() => { m.pollLogs(); return m.logs('a').includes('lỗi tiếng Việt') })
    expect(m.logs('a')).toContain('hello')
    expect(m.logs('a')[0]).toMatch(/^\[manager \d\d:\d\d:\d\d\] Start: /)
    await m.stop('a')
    expect(m.status('a').state).toBe('stopped')
    expect(isAlive(pid)).toBe(false)
    expect(pids().a).toBeUndefined()
  })
  it('needsHealth → starting', () => {
    const m = pm()
    m.start(spec('setInterval(() => {}, 1000)', { needsHealth: true }))
    expect(m.status('a').state).toBe('starting')
  })
  it('thoát code khác 0 → crashed, giữ dòng log cuối', async () => {
    const m = pm()
    m.start(spec("console.error('boom'); process.exit(3)"))
    await waitFor(() => m.status('a').state === 'crashed')
    const st = m.status('a')
    expect(st.message).toBe('Đã thoát (code=3)')
    expect(st.lastLines).toContain('boom')
    expect(st.pid).toBeUndefined()
  })
  it('thoát code 0 → stopped', async () => {
    const m = pm()
    m.start(spec("console.log('done')"))
    await waitFor(() => m.status('a').state === 'stopped')
  })
  it('lệnh không tồn tại → crashed với thông báo', async () => {
    const m = pm()
    m.start(spec('', { command: path.join(dir, 'khong-co.exe'), args: [] }))
    await waitFor(() => m.status('a').state === 'crashed')
    expect(m.status('a').message).toMatch(/Lỗi khởi động/)
  })
  it('start khi đang chạy → throw', () => {
    const m = pm()
    m.start(spec('setInterval(() => {}, 1000)'))
    expect(() => m.start(spec('setInterval(() => {}, 1000)'))).toThrow('Process đang chạy')
  })
  it('emit status khi đổi, không emit khi patch giống hệt', () => {
    const m = pm()
    const seen: string[] = []
    m.on('status', s => seen.push(s.state))
    m.patch('b', { chromeOpen: true })
    m.patch('b', { chromeOpen: true })
    expect(seen).toEqual(['stopped'])
  })
  it('adopt: PID còn sống + image khớp → external; stop giết được', async () => {
    const m1 = pm()
    m1.start(spec('setInterval(() => {}, 1000)'))
    const pid = m1.status('a').pid!
    const m2 = pm()
    await m2.adopt()
    expect(m2.status('a')).toMatchObject({ state: 'external', pid })
    await m2.stop('a')
    expect(m2.status('a').state).toBe('stopped')
    expect(isAlive(pid)).toBe(false)
    expect(pids().a).toBeUndefined()
  })
  it('adopt: image không khớp (PID bị tái sử dụng) → không nhận, xoá bản ghi', async () => {
    fs.writeFileSync(pidFile, JSON.stringify({ a: { pid: process.pid, image: 'flowcaptcha-backend.exe', startedAt: 1 } }))
    const m = pm()
    await m.adopt()
    expect(m.status('a').state).toBe('stopped')
    expect(pids()).toEqual({})
  })
  it('setExternal: gán khi có PID; xoá khi PID đã chết; bỏ qua khi app đang quản lý', () => {
    const m = pm()
    m.setExternal('x', 999999)
    expect(m.status('x')).toMatchObject({ state: 'external', pid: 999999 })
    m.setExternal('x', undefined)
    expect(m.status('x').state).toBe('stopped')
    m.start(spec('setInterval(() => {}, 1000)'))
    m.setExternal('a', 1234)
    expect(m.status('a').state).toBe('running')
  })
})
```

- [ ] **Step 2: Chạy (fail)** — `npx vitest run tests/procman.test.ts` — FAIL.

- [ ] **Step 3: `desktop/src/main/procman.ts`**

```ts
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
  private readonly pidFile: string | null
  private readonly maxLogBytes: number

  constructor(o: PmOptions = {}) {
    super()
    this.kill = o.kill ?? killTree
    this.alive = o.isAlive ?? isAlive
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

  async stop(key: string): Promise<void> {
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
      await this.kill(pid)
      for (let i = 0; i < 50 && this.alive(pid); i++) await sleep(200)
      this.removePid(key)
      this.note(key, `Đã dừng process ngoài PID ${pid}`)
      this.patch(key, { state: 'stopped', pid: undefined, startedAt: undefined })
    }
  }

  /** Đánh dấu process không do phiên này spawn. pid undefined → xoá nếu PID cũ đã chết. */
  setExternal(key: string, pid: number | undefined): void {
    const e = this.entry(key)
    if (e.child || ACTIVE.has(e.status.state)) return
    if (pid) {
      if (e.status.state !== 'external' || e.status.pid !== pid) {
        this.patch(key, { state: 'external', pid, startedAt: undefined, message: undefined, lastLines: undefined })
      }
      return
    }
    if (e.status.state === 'external' && !(e.status.pid && this.alive(e.status.pid))) {
      this.patch(key, { state: 'stopped', pid: undefined })
    }
  }

  /** Nhận lại process từ phiên app trước (pids.json), chỉ khi PID sống và tên image khớp. */
  async adopt(nameOf: (pid: number) => Promise<string | null> = imageName): Promise<void> {
    const recs = this.readPids()
    for (const [key, rec] of Object.entries(recs)) {
      const ok = this.alive(rec.pid) && (await nameOf(rec.pid))?.toLowerCase() === rec.image
      if (ok) this.patch(key, { state: 'external', pid: rec.pid, startedAt: rec.startedAt })
      else delete recs[key]
    }
    this.writePids(recs)
  }

  private readPids(): Record<string, PidRecord> {
    if (!this.pidFile) return {}
    try {
      const v = JSON.parse(fs.readFileSync(this.pidFile, 'utf8'))
      return v && typeof v === 'object' && !Array.isArray(v) ? v : {}
    } catch {
      return {}
    }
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
```

- [ ] **Step 4: Chạy (pass)** — `npx vitest run tests/procman.test.ts` — PASS. Nếu test "lệnh không tồn tại" lỗi vì `spawn` throw đồng bộ: bọc `spawn` trong try/catch, trong catch gọi `this.patch(key, { state: 'crashed', message: \`Lỗi khởi động: ${(err as Error).message}\` })` rồi `return`.

- [ ] **Step 5: Gom thay đổi** — `git add desktop/src/main/procman.ts desktop/tests/procman.test.ts`

---

### Task 7: health, chrome, Manager

**Files:**
- Create: `desktop/src/main/health.ts`, `desktop/src/main/chrome.ts`, `desktop/src/main/manager.ts`
- Create: `desktop/tests/fixtures/fake-backend.cjs`
- Test: `desktop/tests/health.test.ts`, `desktop/tests/chrome.test.ts`, `desktop/tests/manager.test.ts`

**Interfaces:**
- Consumes: mọi thứ của Task 2–6.
- Produces:
  - `interface HttpResult { ok: boolean; status: number; body: unknown; error?: string }`, `getJson(url, timeoutMs): Promise<HttpResult>`
  - `chromeArgs(o: { dataDir; profileDir; cdpPort; port; url }): string[]`, `launchDetached(command, args): void`
  - `interface ManagerDeps { store; pm; backend: BackendCmd; version; env; defaultDataDir; exists(p); listening(); fetchJson(url, ms); launch(cmd, args); ensureDir(p); writeFile(p, s); sleep(ms) }`
  - `class Manager extends EventEmitter` (event `'state'`): `settings`, `instances`, `init()`, `dispose()`, `state(): AppState`, `keys()`, `suggest()`, `saveInstance(inst, originalId): Result`, `deleteInstance(id): Result`, `startInstance(id)`, `stopInstance(id)`, `restartInstance(id)`, `openChrome(id, login)`, `checkReady(id): Promise<Result<unknown>>`, `uiUrl(id): string|null`, `startMint()`, `stopMint()`, `mintLogin(slot)`, `previewTunnel(): Result<string>`, `startTunnel()`, `stopTunnel()`, `startAll()`, `stopAll()`, `saveSettings(s): Result`, `poll(): Promise<void>`, `runningKeys()`, `logs(key)`, `clearLogs(key)`, `logPath(key)`, `pm` (getter trả ProcessManager cho ipc nghe event).

- [ ] **Step 1: Fixture backend giả `desktop/tests/fixtures/fake-backend.cjs`**

```js
// Backend giả cho test Manager: "instance --port N" / "mint --port N".
const http = require('node:http')
const args = process.argv.slice(2)
const mode = args[0]
const port = Number(args[args.indexOf('--port') + 1])
console.log(`fake ${mode} port=${port} base=${process.env.FC_BASE_DIR || process.env.FM_BASE_DIR}`)
if (process.env.FAKE_CRASH) {
  console.error('boom')
  process.exit(3)
}
http
  .createServer((req, res) => {
    res.setHeader('content-type', 'application/json')
    if (req.url === '/api/health' || req.url === '/health') return res.end('{"status":"ok"}')
    if (req.url.startsWith('/api/flow/v3/captcha/status')) return res.end('{"success":true,"ready":true,"cdpPort":1}')
    res.statusCode = 404
    res.end('{}')
  })
  .listen(port, '127.0.0.1')
```

- [ ] **Step 2: Test health + chrome (fail)**

`desktop/tests/health.test.ts`:

```ts
import { afterAll, beforeAll, describe, expect, it } from 'vitest'
import http from 'node:http'
import type { AddressInfo } from 'node:net'
import { getJson } from '../src/main/health'

let srv: http.Server
let base: string
beforeAll(async () => {
  srv = http.createServer((req, res) => {
    if (req.url === '/ok') return res.end('{"status":"ok"}')
    if (req.url === '/text') return res.end('hello')
    if (req.url === '/500') { res.statusCode = 500; return res.end('{"e":1}') }
    // /slow: không trả lời
  })
  await new Promise<void>(r => srv.listen(0, '127.0.0.1', () => r()))
  base = `http://127.0.0.1:${(srv.address() as AddressInfo).port}`
})
afterAll(() => { srv.closeAllConnections(); srv.close() })

describe('getJson', () => {
  it('200 JSON', async () => expect(await getJson(`${base}/ok`, 2000)).toEqual({ ok: true, status: 200, body: { status: 'ok' } }))
  it('không phải JSON → body là text', async () => expect((await getJson(`${base}/text`, 2000)).body).toBe('hello'))
  it('500 → ok false', async () => expect(await getJson(`${base}/500`, 2000)).toMatchObject({ ok: false, status: 500 }))
  it('timeout', async () => expect(await getJson(`${base}/slow`, 300)).toMatchObject({ ok: false, status: 0, error: 'timeout' }))
  it('không kết nối được', async () => expect((await getJson('http://127.0.0.1:1/x', 2000)).ok).toBe(false))
})
```

`desktop/tests/chrome.test.ts`:

```ts
import { describe, expect, it } from 'vitest'
import { chromeArgs } from '../src/main/chrome'

describe('chromeArgs', () => {
  it('đúng flag như setup.md', () => {
    expect(chromeArgs({ dataDir: 'D:\\FC', profileDir: 'chrome-profile-05', cdpPort: 19684, port: 8903, url: 'about:blank' })).toEqual([
      '--user-data-dir=D:\\FC\\chrome-profile-05',
      '--remote-debugging-port=19684',
      '--no-first-run',
      '--no-default-browser-check',
      '--password-store=basic',
      '--disable-sync',
      '--window-size=1280,900',
      '--window-name=chrome-profile-05 | :8903 | CDP 19684',
      'about:blank',
    ])
  })
})
```

- [ ] **Step 3: Chạy (fail)** — `npx vitest run tests/health.test.ts tests/chrome.test.ts` — FAIL.

- [ ] **Step 4: `health.ts`, `chrome.ts`**

`desktop/src/main/health.ts`:

```ts
export interface HttpResult {
  ok: boolean
  status: number
  body: unknown
  error?: string
}

export async function getJson(url: string, timeoutMs: number): Promise<HttpResult> {
  const ac = new AbortController()
  const timer = setTimeout(() => ac.abort(), timeoutMs)
  try {
    const r = await fetch(url, { signal: ac.signal })
    const text = await r.text()
    let body: unknown = text
    try { body = JSON.parse(text) } catch { /* giữ text */ }
    return { ok: r.ok, status: r.status, body }
  } catch (e) {
    const err = e as Error
    return { ok: false, status: 0, body: null, error: err.name === 'AbortError' ? 'timeout' : err.message }
  } finally {
    clearTimeout(timer)
  }
}
```

`desktop/src/main/chrome.ts`:

```ts
import { spawn } from 'node:child_process'
import path from 'node:path'

export function chromeArgs(o: { dataDir: string; profileDir: string; cdpPort: number; port: number; url: string }): string[] {
  return [
    `--user-data-dir=${path.win32.join(o.dataDir, o.profileDir)}`,
    `--remote-debugging-port=${o.cdpPort}`,
    '--no-first-run',
    '--no-default-browser-check',
    '--password-store=basic',
    '--disable-sync',
    '--window-size=1280,900',
    `--window-name=${path.win32.basename(o.profileDir)} | :${o.port} | CDP ${o.cdpPort}`,
    o.url,
  ]
}

/** Mở chương trình độc lập với app (không theo dõi, không giữ log). */
export function launchDetached(command: string, args: string[]): void {
  const c = spawn(command, args, { detached: true, stdio: 'ignore' })
  c.on('error', () => { /* đã kiểm tra tồn tại trước khi gọi */ })
  c.unref()
}
```

- [ ] **Step 5: Chạy (pass)** — `npx vitest run tests/health.test.ts tests/chrome.test.ts` — PASS.

- [ ] **Step 6: Test Manager (fail)**

`desktop/tests/manager.test.ts`:

```ts
import { afterEach, describe, expect, it } from 'vitest'
import fs from 'node:fs'
import net from 'node:net'
import os from 'node:os'
import path from 'node:path'
import { Manager, type ManagerDeps } from '../src/main/manager'
import { ProcessManager } from '../src/main/procman'
import { Store } from '../src/main/store'
import { getJson } from '../src/main/health'
import { instKey, type Instance } from '../src/shared/types'

const FAKE = path.join(__dirname, 'fixtures', 'fake-backend.cjs')
const live: Manager[] = []
afterEach(async () => { for (const m of live.splice(0)) { await m.stopAll(); m.dispose() } })

function freePort(): Promise<number> {
  return new Promise((res, rej) => {
    const s = net.createServer()
    s.listen(0, '127.0.0.1', () => { const p = (s.address() as net.AddressInfo).port; s.close(() => res(p)) })
    s.on('error', rej)
  })
}
async function waitFor(fn: () => boolean | Promise<boolean>, ms = 15000) {
  const end = Date.now() + ms
  while (Date.now() < end) { if (await fn()) return; await new Promise(r => setTimeout(r, 100)) }
  throw new Error('timeout')
}

function setup(over: Partial<ManagerDeps> = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'fcm-mgr-'))
  const pm = new ProcessManager({ pidFile: path.join(dir, 'config', 'pids.json') })
  const launched: { command: string; args: string[] }[] = []
  const deps: ManagerDeps = {
    store: new Store(path.join(dir, 'config')), pm,
    backend: { command: process.execPath, prefixArgs: [FAKE] },
    version: 'test', env: { ...process.env }, defaultDataDir: path.join(dir, 'data'),
    exists: fs.existsSync, listening: async () => new Map(), fetchJson: getJson,
    launch: (command, args) => launched.push({ command, args }),
    ensureDir: p => fs.mkdirSync(p, { recursive: true }), writeFile: (p, s) => fs.writeFileSync(p, s),
    sleep: async () => {}, ...over,
  }
  const m = new Manager(deps)
  live.push(m)
  const dataDir = path.join(dir, 'data')
  expect(m.saveSettings({ ...m.settings, dataDir, browserPath: process.execPath }).ok).toBe(true)
  return { m, pm, dataDir, launched }
}

async function addInstance(m: Manager, o: Partial<Instance> = {}) {
  const port = await freePort()
  const inst: Instance = { ...m.suggest(), port, cdpPort: port + 1, ...o }
  expect(m.saveInstance(inst, null)).toEqual({ ok: true })
  return inst
}

describe('Manager — cấu hình', () => {
  it('cần setup khi chưa có dataDir', () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'fcm-mgr-'))
    const m = new Manager({ ...({} as ManagerDeps), store: new Store(dir), pm: new ProcessManager(), backend: { command: 'x', prefixArgs: [] }, version: 't', env: {}, defaultDataDir: 'D:\\d', exists: () => false, listening: async () => new Map(), fetchJson: getJson, launch: () => {}, ensureDir: () => {}, writeFile: () => {}, sleep: async () => {} })
    expect(m.state()).toMatchObject({ needsSetup: true, defaultDataDir: 'D:\\d', instances: [] })
  })
  it('thêm instance trùng ID → lỗi; sửa giữ nguyên ID → ok', async () => {
    const { m } = setup()
    const a = await addInstance(m)
    expect(m.saveInstance({ ...a, port: a.port + 10 }, null).errors?.join()).toMatch(/đã tồn tại/)
    expect(m.saveInstance({ ...a, name: 'Đổi tên' }, a.id)).toEqual({ ok: true })
    expect(m.instances[0].name).toBe('Đổi tên')
  })
  it('xoá instance', async () => {
    const { m } = setup()
    const a = await addInstance(m)
    expect(m.deleteInstance(a.id)).toEqual({ ok: true })
    expect(m.instances).toEqual([])
  })
})

describe('Manager — vòng đời instance', () => {
  it('start → running qua /api/health → ready → khoá sửa port → stop', async () => {
    const { m, pm, dataDir } = setup()
    const a = await addInstance(m)
    const key = instKey(a.id)
    expect(await m.startInstance(a.id)).toEqual({ ok: true })
    expect(pm.status(key).state).toBe('starting')
    await waitFor(async () => { await m.poll(); return pm.status(key).state === 'running' })

    const ready = await m.checkReady(a.id)
    expect(ready.value).toMatchObject({ ready: true })

    expect(m.saveInstance({ ...a, port: a.port + 100 }, a.id).errors).toEqual(['Dừng instance trước khi đổi ID, port, CDP port, profile hoặc DB'])
    expect(m.saveInstance({ ...a, name: 'ok khi chạy' }, a.id).ok).toBe(true)
    expect(m.deleteInstance(a.id).ok).toBe(false)

    await waitFor(() => { pm.pollLogs(); return m.logs(key).some(l => l.startsWith(`fake instance port=${a.port} base=${dataDir}`)) })
    expect(fs.existsSync(path.join(dataDir, 'logs', `inst-${a.id}.log`))).toBe(true)

    expect(await m.stopInstance(a.id)).toEqual({ ok: true })
    expect(pm.status(key).state).toBe('stopped')
  })
  it('backend thoát ngay → crashed với log cuối', async () => {
    const { m, pm } = setup({ env: { ...process.env, FAKE_CRASH: '1' } })
    const a = await addInstance(m)
    await m.startInstance(a.id)
    await waitFor(() => pm.status(instKey(a.id)).state === 'crashed')
    expect(pm.status(instKey(a.id)).lastLines).toContain('boom')
  })
  it('port đang bị process khác chiếm → lỗi + external', async () => {
    const { m, pm } = setup({ listening: async () => new Map([[0, 0]]) })
    const a = await addInstance(m)
    ;(m as unknown as { d: ManagerDeps }).d.listening = async () => new Map([[a.port, 4242]])
    const r = await m.startInstance(a.id)
    expect(r.errors).toEqual([`Port ${a.port} đang bị process PID 4242 chiếm`])
    expect(pm.status(instKey(a.id))).toMatchObject({ state: 'external', pid: 4242 })
  })
  it('thiếu backend exe → lỗi rõ, không đổi trạng thái', async () => {
    const { m, pm } = setup({ backend: { command: 'C:\\khong-co\\flowcaptcha-backend.exe', prefixArgs: [] } })
    const a = await addInstance(m)
    expect((await m.startInstance(a.id)).errors).toEqual(['Không tìm thấy backend: C:\\khong-co\\flowcaptcha-backend.exe'])
    expect(pm.status(instKey(a.id)).state).toBe('stopped')
  })
  it('poll đánh dấu external khi port có process nghe, và chromeOpen theo CDP port', async () => {
    const { m, pm } = setup()
    const a = await addInstance(m)
    ;(m as unknown as { d: ManagerDeps }).d.listening = async () => new Map([[a.port, 999999], [a.cdpPort, 1]])
    await m.poll()
    expect(pm.status(instKey(a.id))).toMatchObject({ state: 'external', pid: 999999, chromeOpen: true })
  })
})

describe('Manager — Chrome, tunnel, mint', () => {
  it('openChrome: gọi launch với đúng tham số; CDP đang mở → lỗi', async () => {
    const { m, launched, dataDir } = setup()
    const a = await addInstance(m)
    expect(await m.openChrome(a.id, true)).toEqual({ ok: true })
    expect(launched[0].command).toBe(process.execPath)
    expect(launched[0].args).toContain(`--user-data-dir=${path.win32.join(dataDir, a.profileDir)}`)
    expect(launched[0].args[launched[0].args.length - 1]).toBe('https://flow.google.com/')
    ;(m as unknown as { d: ManagerDeps }).d.listening = async () => new Map([[a.cdpPort, 1]])
    expect((await m.openChrome(a.id, false)).errors?.[0]).toMatch(/đang mở/)
  })
  it('openChrome: không tìm thấy Chrome → lỗi', async () => {
    const { m } = setup()
    const a = await addInstance(m)
    m.saveSettings({ ...m.settings, browserPath: 'C:\\khong-co\\chrome.exe' })
    expect((await m.openChrome(a.id, false)).errors?.[0]).toMatch(/Không tìm thấy Chrome/)
  })
  it('tunnel: thiếu hostname → lỗi; đủ → ghi cloudflared.yml', async () => {
    const { m, dataDir } = setup()
    const a = await addInstance(m)
    m.saveSettings({ ...m.settings, cloudflaredPath: process.execPath, tunnel: { enabled: true, tunnelId: 'tid', credentialsFile: 'C:\\c.json', protocol: 'http2' } })
    expect((await m.startTunnel()).errors).toEqual(['Chưa có instance nào có hostname'])
    m.saveInstance({ ...a, hostname: 'x.example.com' }, a.id)
    expect(m.previewTunnel().value).toContain(`service: http://localhost:${a.port}`)
    expect(await m.startTunnel()).toEqual({ ok: true })
    expect(fs.readFileSync(path.join(dataDir, 'cloudflared.yml'), 'utf8')).toContain('hostname: x.example.com')
  })
  it('mint: start → running qua /health; mintLogin bị chặn khi mint chạy', async () => {
    const { m, pm } = setup()
    const port = await freePort()
    expect(m.saveSettings({ ...m.settings, mint: { ...m.settings.mint, port } }).ok).toBe(true)
    expect(await m.startMint()).toEqual({ ok: true })
    await waitFor(async () => { await m.poll(); return pm.status('mint').state === 'running' })
    expect((await m.mintLogin(1)).errors).toEqual(['Dừng mint-service trước khi đăng nhập slot'])
    await m.stopMint()
    expect((await m.mintLogin(9)).errors).toEqual(['Slot phải từ 1 đến 2'])
  })
  it('đổi dataDir khi còn process chạy → lỗi', async () => {
    const { m } = setup()
    const a = await addInstance(m)
    await m.startInstance(a.id)
    expect(m.saveSettings({ ...m.settings, dataDir: 'D:\\khac' }).errors).toEqual(['Dừng tất cả process trước khi đổi thư mục dữ liệu'])
  })
  it('startAll chỉ chạy instance autoStart, gom lỗi', async () => {
    const { m, pm } = setup()
    const a = await addInstance(m)
    const b = await addInstance(m, { id: '02', name: 'B', profileDir: 'p2', dbPath: 'd2.db', autoStart: false })
    expect(await m.startAll()).toEqual({ ok: true })
    expect(pm.status(instKey(a.id)).state).toBe('starting')
    expect(pm.status(instKey(b.id)).state).toBe('stopped')
    await m.stopAll()
    expect(pm.status(instKey(a.id)).state).toBe('stopped')
  })
})
```

- [ ] **Step 7: Chạy (fail)** — `npx vitest run tests/manager.test.ts` — FAIL.

- [ ] **Step 8: `desktop/src/main/manager.ts`**

```ts
import { EventEmitter } from 'node:events'
import path from 'node:path'
import type { AppState, Instance, Result, Settings } from '../shared/types'
import { instKey } from '../shared/types'
import { suggestInstance } from './allocate'
import { chromeArgs } from './chrome'
import { browserCandidates, cloudflaredCandidates, resolveTool } from './detect'
import { buildInstanceEnv, buildMintEnv, cleanBaseEnv } from './env'
import type { HttpResult } from './health'
import type { BackendCmd } from './paths'
import type { ProcessManager } from './procman'
import type { Store } from './store'
import { buildTunnelYaml } from './tunnelYaml'
import { mintPorts, mintSlotCount, validateInstance, validateSettings, validateTunnel } from './validate'

export interface ManagerDeps {
  store: Store
  pm: ProcessManager
  backend: BackendCmd
  version: string
  env: NodeJS.ProcessEnv
  defaultDataDir: string
  exists(p: string): boolean
  listening(): Promise<Map<number, number>>
  fetchJson(url: string, timeoutMs: number): Promise<HttpResult>
  launch(command: string, args: string[]): void
  ensureDir(p: string): void
  writeFile(p: string, data: string): void
  sleep(ms: number): Promise<void>
}

const OK: Result = { ok: true }
const fail = (...errors: string[]): Result<never> => ({ ok: false, errors })
const LOCKED: (keyof Instance)[] = ['id', 'port', 'cdpPort', 'profileDir', 'dbPath']
const STARTING_TIMEOUT_MS = 60_000

export class Manager extends EventEmitter {
  settings: Settings
  instances: Instance[]
  private fails = new Map<string, number>()
  private polling = false
  private pollTimer?: NodeJS.Timeout
  private tailTimer?: NodeJS.Timeout

  constructor(private d: ManagerDeps) {
    super()
    this.settings = d.store.loadSettings()
    this.instances = d.store.loadInstances()
  }

  get pm(): ProcessManager {
    return this.d.pm
  }

  async init(): Promise<void> {
    this.attachLogs()
    await this.d.pm.adopt()
    this.tailTimer = setInterval(() => this.d.pm.pollLogs(), 500)
    this.schedulePoll(0)
  }

  dispose(): void {
    clearTimeout(this.pollTimer)
    clearInterval(this.tailTimer)
    this.pollTimer = undefined
    this.tailTimer = undefined
  }

  private schedulePoll(ms: number): void {
    this.pollTimer = setTimeout(async () => {
      await this.poll().catch(() => {})
      if (this.pollTimer === undefined) return
      const fast = this.keys().some(k => this.d.pm.status(k).state === 'starting')
      this.schedulePoll(fast ? 1000 : 5000)
    }, ms)
  }

  keys(): string[] {
    return [...this.instances.map(i => instKey(i.id)), 'mint', 'mint-login', 'tunnel']
  }

  private logFile(key: string): string | null {
    return this.settings.dataDir ? path.join(this.settings.dataDir, 'logs', `${key.replace(':', '-')}.log`) : null
  }

  private attachLogs(): void {
    for (const k of this.keys()) {
      const f = this.logFile(k)
      if (f) this.d.pm.attachLog(k, f)
    }
  }

  private changed(): void {
    this.attachLogs()
    this.emit('state')
  }

  browserPath(): string {
    return resolveTool(this.settings.browserPath, browserCandidates(this.d.env), this.d.exists)
  }

  cloudflaredPath(): string {
    return resolveTool(this.settings.cloudflaredPath, cloudflaredCandidates(this.d.env), this.d.exists)
  }

  state(): AppState {
    return {
      settings: this.settings,
      instances: this.instances,
      statuses: Object.fromEntries(this.keys().map(k => [k, this.d.pm.status(k)])),
      version: this.d.version,
      needsSetup: !this.settings.dataDir,
      defaultDataDir: this.d.defaultDataDir,
      detected: {
        browserPath: this.browserPath(),
        cloudflaredPath: this.cloudflaredPath(),
        backend: this.d.backend.command,
        backendFound: this.d.exists(this.d.backend.command),
      },
    }
  }

  private find(id: string): Instance | undefined {
    return this.instances.find(i => i.id === id)
  }

  /** Đang có process (của app hoặc external) cho key. */
  private busy(key: string): boolean {
    const s = this.d.pm.status(key).state
    return s !== 'stopped' && s !== 'crashed'
  }

  runningKeys(): string[] { return this.d.pm.runningKeys() }
  logs(key: string): string[] { return this.d.pm.logs(key) }
  clearLogs(key: string): void { this.d.pm.clearLogs(key) }
  logPath(key: string): string | null { return this.d.pm.logPath(key) }

  uiUrl(id: string): string | null {
    const i = this.find(id)
    return i ? `http://127.0.0.1:${i.port}/ui/` : null
  }

  suggest(): Instance {
    return suggestInstance(this.instances, this.settings.mint)
  }

  saveInstance(inst: Instance, originalId: string | null): Result {
    const old = originalId === null ? undefined : this.find(originalId)
    if (originalId !== null && !old) return fail('Không tìm thấy instance')
    const others = originalId === null ? this.instances : this.instances.filter(i => i.id !== originalId)
    const errors = validateInstance(inst, others, this.settings.mint)
    if (errors.length) return fail(...errors)
    if (old && this.busy(instKey(old.id)) && LOCKED.some(k => old[k] !== inst[k])) {
      return fail('Dừng instance trước khi đổi ID, port, CDP port, profile hoặc DB')
    }
    const list = old ? this.instances.map(i => (i.id === old.id ? inst : i)) : [...this.instances, inst]
    this.d.store.saveInstances(list)
    this.instances = list
    this.changed()
    return OK
  }

  deleteInstance(id: string): Result {
    if (!this.find(id)) return fail('Không tìm thấy instance')
    if (this.busy(instKey(id))) return fail('Dừng instance trước khi xoá')
    const list = this.instances.filter(i => i.id !== id)
    this.d.store.saveInstances(list)
    this.instances = list
    this.changed()
    return OK
  }

  private preflight(): string[] {
    const e: string[] = []
    if (!this.settings.dataDir) e.push('Chưa chọn thư mục dữ liệu (Settings)')
    if (!this.d.exists(this.d.backend.command)) e.push(`Không tìm thấy backend: ${this.d.backend.command}`)
    return e
  }

  private spawn(o: { key: string; args: string[]; env: Record<string, string>; needsHealth: boolean; command?: string }): Result {
    this.d.ensureDir(this.settings.dataDir)
    const command = o.command ?? this.d.backend.command
    const args = o.command ? o.args : [...this.d.backend.prefixArgs, ...o.args]
    try {
      this.d.pm.start({ key: o.key, command, args, cwd: this.settings.dataDir, env: o.env, logFile: this.logFile(o.key)!, needsHealth: o.needsHealth })
    } catch (e) {
      return fail((e as Error).message)
    }
    this.fails.delete(o.key)
    return OK
  }

  async startInstance(id: string): Promise<Result> {
    const inst = this.find(id)
    if (!inst) return fail('Không tìm thấy instance')
    const key = instKey(id)
    if (this.busy(key)) return OK
    const pre = this.preflight()
    if (pre.length) return fail(...pre)
    const errors = validateInstance(inst, this.instances.filter(i => i.id !== id), this.settings.mint)
    if (errors.length) return fail(...errors)
    const pid = (await this.d.listening()).get(inst.port)
    if (pid) {
      this.d.pm.setExternal(key, pid)
      return fail(`Port ${inst.port} đang bị process PID ${pid} chiếm`)
    }
    return this.spawn({
      key, args: ['instance', '--port', String(inst.port)],
      env: buildInstanceEnv(this.d.env, inst, this.settings, this.browserPath()), needsHealth: true,
    })
  }

  async stopInstance(id: string): Promise<Result> {
    if (!this.find(id)) return fail('Không tìm thấy instance')
    await this.d.pm.stop(instKey(id))
    return OK
  }

  async restartInstance(id: string): Promise<Result> {
    const r = await this.stopInstance(id)
    return r.ok ? this.startInstance(id) : r
  }

  async openChrome(id: string, login: boolean): Promise<Result> {
    const inst = this.find(id)
    if (!inst) return fail('Không tìm thấy instance')
    if (!this.settings.dataDir) return fail('Chưa chọn thư mục dữ liệu (Settings)')
    const browser = this.browserPath()
    if (!browser) return fail('Không tìm thấy Chrome/Edge — đặt đường dẫn trình duyệt trong Settings')
    if ((await this.d.listening()).has(inst.cdpPort)) return fail(`Chrome của profile này đang mở (CDP port ${inst.cdpPort} đang được dùng)`)
    this.d.launch(browser, chromeArgs({
      dataDir: this.settings.dataDir, profileDir: inst.profileDir, cdpPort: inst.cdpPort, port: inst.port,
      url: login ? 'https://flow.google.com/' : 'about:blank',
    }))
    return OK
  }

  async checkReady(id: string): Promise<Result<unknown>> {
    const inst = this.find(id)
    if (!inst) return fail('Không tìm thấy instance')
    const s = this.d.pm.status(instKey(id)).state
    if (s !== 'running' && s !== 'external') return fail('Instance chưa chạy')
    const r = await this.d.fetchJson(`http://127.0.0.1:${inst.port}/api/flow/v3/captcha/status`, 60_000)
    return r.ok ? { ok: true, value: r.body } : { ok: false, value: r.body, errors: [r.error ?? `HTTP ${r.status}`] }
  }

  async startMint(): Promise<Result> {
    if (this.busy('mint')) return OK
    const pre = this.preflight()
    if (pre.length) return fail(...pre)
    const errors = validateSettings(this.settings, this.instances)
    if (errors.length) return fail(...errors)
    if (this.busy('mint-login')) return fail('Đang đăng nhập slot mint — đóng cửa sổ Chrome đăng nhập trước')
    const listening = await this.d.listening()
    for (const p of mintPorts(this.settings.mint)) {
      const pid = listening.get(p)
      if (!pid) continue
      if (p === this.settings.mint.port) this.d.pm.setExternal('mint', pid)
      return fail(`Port ${p} đang bị process PID ${pid} chiếm`)
    }
    return this.spawn({
      key: 'mint', args: ['mint', '--port', String(this.settings.mint.port)],
      env: buildMintEnv(this.d.env, this.settings, this.browserPath()), needsHealth: true,
    })
  }

  async stopMint(): Promise<Result> {
    await this.d.pm.stop('mint')
    return OK
  }

  async mintLogin(slot: number): Promise<Result> {
    if (this.busy('mint')) return fail('Dừng mint-service trước khi đăng nhập slot')
    if (this.busy('mint-login')) return fail('Đang có một cửa sổ đăng nhập mint mở')
    const n = mintSlotCount(this.settings.mint)
    if (!Number.isInteger(slot) || slot < 1 || slot > n) return fail(`Slot phải từ 1 đến ${n}`)
    const pre = this.preflight()
    if (pre.length) return fail(...pre)
    return this.spawn({
      key: 'mint-login', args: ['mint-login', String(slot)],
      env: buildMintEnv(this.d.env, this.settings, this.browserPath()), needsHealth: false,
    })
  }

  previewTunnel(): Result<string> {
    return { ok: true, value: buildTunnelYaml(this.settings.tunnel, this.instances) }
  }

  async startTunnel(): Promise<Result> {
    if (this.busy('tunnel')) return OK
    if (!this.settings.dataDir) return fail('Chưa chọn thư mục dữ liệu (Settings)')
    const errors = validateTunnel(this.settings.tunnel, this.instances)
    if (errors.length) return fail(...errors)
    const cf = this.cloudflaredPath()
    if (!cf) return fail('Không tìm thấy cloudflared.exe — cài cloudflared hoặc đặt đường dẫn trong Settings')
    const yml = path.join(this.settings.dataDir, 'cloudflared.yml')
    this.d.ensureDir(this.settings.dataDir)
    this.d.writeFile(yml, buildTunnelYaml(this.settings.tunnel, this.instances))
    return this.spawn({ key: 'tunnel', command: cf, args: ['tunnel', '--config', yml, 'run'], env: cleanBaseEnv(this.d.env), needsHealth: false })
  }

  async stopTunnel(): Promise<Result> {
    await this.d.pm.stop('tunnel')
    return OK
  }

  async startAll(): Promise<Result> {
    const errors: string[] = []
    const collect = (label: string, r: Result) => { if (!r.ok) errors.push(...(r.errors ?? []).map(e => `${label}: ${e}`)) }
    if (this.settings.mint.enabled) collect('Mint', await this.startMint())
    const auto = this.instances.filter(i => i.autoStart)
    for (const [n, i] of auto.entries()) {
      const wasBusy = this.busy(instKey(i.id))
      collect(i.name, await this.startInstance(i.id))
      if (!wasBusy && n < auto.length - 1) await this.d.sleep(2000)
    }
    if (this.settings.tunnel.enabled) collect('Tunnel', await this.startTunnel())
    return errors.length ? fail(...errors) : OK
  }

  async stopAll(): Promise<Result> {
    await this.d.pm.stop('tunnel')
    await Promise.all(this.instances.map(i => this.d.pm.stop(instKey(i.id))))
    await this.d.pm.stop('mint')
    await this.d.pm.stop('mint-login')
    return OK
  }

  saveSettings(s: Settings): Result {
    if (s.dataDir !== this.settings.dataDir && this.runningKeys().length) return fail('Dừng tất cả process trước khi đổi thư mục dữ liệu')
    const errors = validateSettings(s, this.instances)
    if (errors.length) return fail(...errors)
    this.d.store.saveSettings(s)
    this.settings = s
    this.changed()
    return OK
  }

  async poll(): Promise<void> {
    if (this.polling) return
    this.polling = true
    try {
      const listening = await this.d.listening()
      const checks = this.instances.map(async inst => {
        const key = instKey(inst.id)
        this.d.pm.setExternal(key, listening.get(inst.port))
        this.d.pm.patch(key, { chromeOpen: listening.has(inst.cdpPort) })
        await this.checkHealth(key, `http://127.0.0.1:${inst.port}/api/health`)
      })
      this.d.pm.setExternal('mint', listening.get(this.settings.mint.port))
      checks.push(this.checkHealth('mint', `http://127.0.0.1:${this.settings.mint.port}/health`))
      await Promise.all(checks)
    } finally {
      this.polling = false
    }
  }

  private async checkHealth(key: string, url: string): Promise<void> {
    const st = this.d.pm.status(key)
    if (st.state !== 'starting' && st.state !== 'running' && st.state !== 'external') return
    const r = await this.d.fetchJson(url, 3000)
    const cur = this.d.pm.status(key)
    if (cur.state !== st.state) return // đổi trạng thái trong lúc chờ
    if (r.ok) {
      this.fails.set(key, 0)
      const degraded = (r.body as { status?: string } | null)?.status === 'degraded'
      const message = degraded ? 'Chưa có slot mint nào ready' : undefined
      this.d.pm.patch(key, cur.state === 'starting' ? { state: 'running', unhealthy: false, message } : { unhealthy: false, message })
      return
    }
    if (cur.state === 'starting') {
      if (Date.now() - (cur.startedAt ?? Date.now()) > STARTING_TIMEOUT_MS) this.d.pm.patch(key, { message: 'Chưa phản hồi /api/health sau 60s' })
      return
    }
    const n = (this.fails.get(key) ?? 0) + 1
    this.fails.set(key, n)
    if (n >= 3) this.d.pm.patch(key, { unhealthy: true })
  }
}
```

- [ ] **Step 9: Chạy (pass)** — `npx vitest run` — PASS toàn bộ. `npm run typecheck` — không lỗi.

- [ ] **Step 10: Gom thay đổi** — `git add desktop/src/main desktop/tests`

---

### Task 8: Electron shell — ipc, preload, index (window, tray, quit), icon

**Files:**
- Create: `desktop/scripts/make-icon.mjs`, `desktop/build/icon.png` (sinh ra)
- Create: `desktop/src/main/ipc.ts`
- Modify (thay toàn bộ): `desktop/src/main/index.ts`, `desktop/src/preload/index.ts`

**Interfaces:**
- Consumes: `Manager` (Task 7), `Api` (Task 2).
- Produces: `window.api` đúng `Api`; kênh IPC `api:<method>`; event `evt:status`, `evt:log`, `evt:state`.

- [ ] **Step 1: `desktop/scripts/make-icon.mjs`**

```js
// Sinh build/icon.png 256x256: ô vuông bo góc nền tối, vòng cyan, chấm xanh lá.
import { deflateSync } from 'node:zlib'
import { mkdirSync, writeFileSync } from 'node:fs'

const S = 256
const crcTable = Array.from({ length: 256 }, (_, n) => {
  let c = n
  for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1
  return c >>> 0
})
const crc32 = buf => {
  let c = 0xffffffff
  for (const b of buf) c = crcTable[(c ^ b) & 0xff] ^ (c >>> 8)
  return (c ^ 0xffffffff) >>> 0
}
const chunk = (type, data) => {
  const len = Buffer.alloc(4)
  len.writeUInt32BE(data.length)
  const td = Buffer.concat([Buffer.from(type), data])
  const crc = Buffer.alloc(4)
  crc.writeUInt32BE(crc32(td))
  return Buffer.concat([len, td, crc])
}

const raw = Buffer.alloc((S * 4 + 1) * S)
const R = 48
for (let y = 0; y < S; y++) {
  raw[y * (S * 4 + 1)] = 0
  for (let x = 0; x < S; x++) {
    const i = y * (S * 4 + 1) + 1 + x * 4
    const dx = Math.max(0, Math.abs(x - 127.5) - (128 - R))
    const dy = Math.max(0, Math.abs(y - 127.5) - (128 - R))
    if (dx * dx + dy * dy > R * R) continue // trong suốt
    const d = Math.hypot(x - 127.5, y - 127.5)
    let rgb = [15, 23, 42]
    if (d >= 60 && d <= 84) rgb = [34, 211, 238]
    else if (d <= 30) rgb = [34, 197, 94]
    raw[i] = rgb[0]; raw[i + 1] = rgb[1]; raw[i + 2] = rgb[2]; raw[i + 3] = 255
  }
}
const ihdr = Buffer.alloc(13)
ihdr.writeUInt32BE(S, 0)
ihdr.writeUInt32BE(S, 4)
ihdr[8] = 8
ihdr[9] = 6
const png = Buffer.concat([
  Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
  chunk('IHDR', ihdr),
  chunk('IDAT', deflateSync(raw)),
  chunk('IEND', Buffer.alloc(0)),
])
mkdirSync('build', { recursive: true })
writeFileSync('build/icon.png', png)
console.log('build/icon.png')
```

Run: `cd desktop; npm run icon` — Expected: in `build/icon.png`, file tồn tại (~3–6KB).

- [ ] **Step 2: `desktop/src/main/ipc.ts`**

```ts
import { BrowserWindow, dialog, ipcMain, shell } from 'electron'
import type { ProcStatus, Settings, Instance } from '../shared/types'
import type { Manager } from './manager'

export function registerIpc(m: Manager, getWin: () => BrowserWindow | null): void {
  const send = (ch: string, ...args: unknown[]) => {
    const w = getWin()
    if (w && !w.isDestroyed()) w.webContents.send(ch, ...args)
  }
  const h = (name: string, fn: (...a: never[]) => unknown) => ipcMain.handle(`api:${name}`, (_e, ...args) => (fn as (...a: unknown[]) => unknown)(...args))

  h('getState', () => m.state())
  h('suggestInstance', () => m.suggest())
  h('saveInstance', (inst: Instance, originalId: string | null) => m.saveInstance(inst, originalId))
  h('deleteInstance', (id: string) => m.deleteInstance(id))
  h('startInstance', (id: string) => m.startInstance(id))
  h('stopInstance', (id: string) => m.stopInstance(id))
  h('restartInstance', (id: string) => m.restartInstance(id))
  h('openChrome', (id: string, login: boolean) => m.openChrome(id, login))
  h('checkReady', (id: string) => m.checkReady(id))
  h('openUi', async (id: string) => {
    const url = m.uiUrl(id)
    if (!url) return { ok: false, errors: ['Không tìm thấy instance'] }
    await shell.openExternal(url)
    return { ok: true }
  })
  h('startAll', () => m.startAll())
  h('stopAll', () => m.stopAll())
  h('startMint', () => m.startMint())
  h('stopMint', () => m.stopMint())
  h('mintLogin', (slot: number) => m.mintLogin(slot))
  h('startTunnel', () => m.startTunnel())
  h('stopTunnel', () => m.stopTunnel())
  h('previewTunnel', () => m.previewTunnel())
  h('saveSettings', (s: Settings) => m.saveSettings(s))
  h('chooseDirectory', async (current: string) => {
    const w = getWin()
    const opts = { defaultPath: current || undefined, properties: ['openDirectory', 'createDirectory'] as ('openDirectory' | 'createDirectory')[] }
    const r = w ? await dialog.showOpenDialog(w, opts) : await dialog.showOpenDialog(opts)
    return r.canceled ? null : r.filePaths[0]
  })
  h('chooseFile', async (current: string) => {
    const w = getWin()
    const opts = { defaultPath: current || undefined, properties: ['openFile'] as 'openFile'[] }
    const r = w ? await dialog.showOpenDialog(w, opts) : await dialog.showOpenDialog(opts)
    return r.canceled ? null : r.filePaths[0]
  })
  h('getLogs', (key: string) => m.logs(key))
  h('clearLogs', (key: string) => m.clearLogs(key))
  h('openLogFile', async (key: string) => {
    const f = m.logPath(key)
    if (f) await shell.openPath(f)
  })

  m.pm.on('status', (s: ProcStatus) => send('evt:status', s))
  m.on('state', () => send('evt:state'))

  // Gom log 100ms để renderer không bị dội event
  const pending = new Map<string, string[]>()
  let timer: NodeJS.Timeout | undefined
  m.pm.on('log', (key: string, lines: string[]) => {
    pending.set(key, [...(pending.get(key) ?? []), ...lines])
    timer ??= setTimeout(() => {
      timer = undefined
      for (const [k, l] of pending) send('evt:log', k, l)
      pending.clear()
    }, 100)
  })
}
```

- [ ] **Step 3: `desktop/src/preload/index.ts`**

```ts
import { contextBridge, ipcRenderer, type IpcRendererEvent } from 'electron'
import type { Api, ProcStatus } from '../shared/types'

const METHODS = [
  'getState', 'suggestInstance', 'saveInstance', 'deleteInstance', 'startInstance', 'stopInstance',
  'restartInstance', 'openChrome', 'checkReady', 'openUi', 'startAll', 'stopAll', 'startMint', 'stopMint',
  'mintLogin', 'startTunnel', 'stopTunnel', 'previewTunnel', 'saveSettings', 'chooseDirectory', 'chooseFile',
  'getLogs', 'clearLogs', 'openLogFile',
] as const

const api: Record<string, unknown> = {}
for (const name of METHODS) api[name] = (...args: unknown[]) => ipcRenderer.invoke(`api:${name}`, ...args)

function listen(channel: string, handler: (...args: never[]) => void): () => void {
  const f = (_e: IpcRendererEvent, ...args: unknown[]) => (handler as (...a: unknown[]) => void)(...args)
  ipcRenderer.on(channel, f)
  return () => { ipcRenderer.removeListener(channel, f) }
}
api.onStatus = (cb: (s: ProcStatus) => void) => listen('evt:status', cb)
api.onLog = (cb: (key: string, lines: string[]) => void) => listen('evt:log', cb)
api.onStateChanged = (cb: () => void) => listen('evt:state', cb)

contextBridge.exposeInMainWorld('api', api as unknown as Api)
```

- [ ] **Step 4: `desktop/src/main/index.ts`**

```ts
import { app, BrowserWindow, dialog, Menu, nativeImage, Tray } from 'electron'
import fs from 'node:fs'
import path from 'node:path'
import { getJson } from './health'
import { launchDetached } from './chrome'
import { registerIpc } from './ipc'
import { Manager } from './manager'
import { resolveBackend } from './paths'
import { listeningPorts } from './ports'
import { ProcessManager } from './procman'
import { Store } from './store'

let win: BrowserWindow | null = null
let tray: Tray | null = null
let manager: Manager
let quitting = false

const root = path.join(app.getPath('appData'), 'FlowCaptchaManager')
const iconPath = app.isPackaged ? path.join(process.resourcesPath, 'icon.png') : path.join(__dirname, '../../build/icon.png')
const isPortable = !!process.env.PORTABLE_EXECUTABLE_FILE

function showWindow(): void {
  if (!win) return
  if (win.isMinimized()) win.restore()
  win.show()
  win.focus()
}

function createWindow(): void {
  win = new BrowserWindow({
    width: 1320, height: 840, minWidth: 980, minHeight: 600, title: 'FlowCaptcha Manager', icon: iconPath,
    backgroundColor: '#020617', show: false,
    webPreferences: { preload: path.join(__dirname, '../preload/index.js'), contextIsolation: true, nodeIntegration: false, sandbox: true },
  })
  win.setMenuBarVisibility(false)
  win.once('ready-to-show', () => win?.show())
  win.on('close', e => {
    if (!quitting) {
      e.preventDefault()
      win?.hide()
    }
  })
  if (process.env.ELECTRON_RENDERER_URL) win.loadURL(process.env.ELECTRON_RENDERER_URL)
  else win.loadFile(path.join(__dirname, '../renderer/index.html'))
}

async function reportAll(p: Promise<{ ok: boolean; errors?: string[] }>): Promise<void> {
  const r = await p
  if (!r.ok) dialog.showErrorBox('FlowCaptcha Manager', (r.errors ?? []).join('\n'))
}

function createTray(): void {
  tray = new Tray(nativeImage.createFromPath(iconPath).resize({ width: 16, height: 16 }))
  tray.setToolTip('FlowCaptcha Manager')
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: 'Hiện cửa sổ', click: showWindow },
    { type: 'separator' },
    { label: 'Start all', click: () => void reportAll(manager.startAll()) },
    { label: 'Stop all', click: () => void reportAll(manager.stopAll()) },
    { type: 'separator' },
    { label: 'Thoát', click: () => void requestQuit() },
  ]))
  tray.on('double-click', showWindow)
}

async function requestQuit(): Promise<void> {
  const running = manager.runningKeys()
  if (running.length) {
    const buttons = isPortable ? ['Dừng tất cả rồi thoát', 'Huỷ'] : ['Dừng tất cả rồi thoát', 'Thoát nhưng để chạy', 'Huỷ']
    const opts = {
      type: 'question' as const, buttons, defaultId: 0, cancelId: buttons.length - 1, title: 'Thoát FlowCaptcha Manager',
      message: `Còn ${running.length} process đang chạy.`,
      detail: isPortable ? 'Bản portable phải dừng process trước khi thoát.' : 'Chọn "Thoát nhưng để chạy" để instance tiếp tục phục vụ; lần mở app sau sẽ nhận lại.',
    }
    const { response } = win ? await dialog.showMessageBox(win, opts) : await dialog.showMessageBox(opts)
    if (response === buttons.length - 1) return
    if (response === 0) await manager.stopAll()
  }
  manager.dispose()
  quitting = true
  tray?.destroy()
  app.quit()
}

if (!app.requestSingleInstanceLock()) {
  app.quit()
} else {
  app.on('second-instance', showWindow)
  app.on('window-all-closed', () => { /* chạy tiếp dưới tray */ })
  app.on('before-quit', e => {
    if (!quitting) {
      e.preventDefault()
      void requestQuit()
    }
  })

  app.whenReady().then(async () => {
    const cfgDir = path.join(root, 'config')
    const pm = new ProcessManager({ pidFile: path.join(cfgDir, 'pids.json') })
    manager = new Manager({
      store: new Store(cfgDir), pm,
      backend: resolveBackend({ isPackaged: app.isPackaged, resourcesPath: process.resourcesPath, repoRoot: path.resolve(__dirname, '../../..'), exists: fs.existsSync }),
      version: app.getVersion(), env: process.env, defaultDataDir: path.join(root, 'data'),
      exists: fs.existsSync, listening: listeningPorts, fetchJson: getJson, launch: launchDetached,
      ensureDir: d => fs.mkdirSync(d, { recursive: true }), writeFile: (p, s) => fs.writeFileSync(p, s, 'utf8'),
      sleep: ms => new Promise(r => setTimeout(r, ms)),
    })
    registerIpc(manager, () => win)
    await manager.init()
    createWindow()
    createTray()
    if (manager.settings.startAllOnLaunch && manager.settings.dataDir) void reportAll(manager.startAll())
  })
}
```

- [ ] **Step 5: Typecheck + build** — Run: `npm run typecheck; npm run build` — Expected: không lỗi; có `out/preload/index.js`.

- [ ] **Step 6: Chạy thử app (khói)** — Run (background, 15s rồi kill): `npx electron-vite preview` hoặc `npx electron .` sau khi build. Expected: cửa sổ mở (renderer tạm "FlowCaptcha Manager"), icon tray xuất hiện, console không có lỗi `Unable to load preload`. Đóng cửa sổ → ẩn xuống tray; tray "Thoát" → app thoát.

- [ ] **Step 7: Gom thay đổi** — `git add desktop/scripts/make-icon.mjs desktop/build/icon.png desktop/src/main desktop/src/preload`

---

### Task 9: Renderer UI

**Files:**
- Create: `desktop/src/renderer/env.d.ts`, `api.ts`, `format.ts`, `useAppState.ts`, `App.tsx`
- Create: `desktop/src/renderer/components/{Toast,StatusBadge,Field,KeyValueEditor,Modal,LogPanel,InstanceForm}.tsx`
- Create: `desktop/src/renderer/pages/{SetupScreen,InstancesPage,MintPage,TunnelPage,SettingsPage}.tsx`
- Modify (thay toàn bộ): `desktop/src/renderer/main.tsx`, `desktop/src/renderer/index.css`
- Test: `desktop/tests/format.test.ts`

**Interfaces:**
- Consumes: `window.api: Api`, `AppState`, `instKey`.
- Produces: `fmtUptime(ms: number): string` (`format.ts`).

- [ ] **Step 1: Test format (fail)**

`desktop/tests/format.test.ts`:

```ts
import { describe, expect, it } from 'vitest'
import { fmtUptime } from '../src/renderer/format'

describe('fmtUptime', () => {
  it.each([[0, '0s'], [59_000, '59s'], [61_000, '1m 1s'], [3_723_000, '1h 2m 3s'], [90_061_000, '1d 1h 1m']])('%d → %s', (ms, s) => {
    expect(fmtUptime(ms)).toBe(s)
  })
})
```

Run: `npx vitest run tests/format.test.ts` — FAIL.

- [ ] **Step 2: `format.ts`, `env.d.ts`, `api.ts`, `index.css`**

`desktop/src/renderer/format.ts`:

```ts
export function fmtUptime(ms: number): string {
  let s = Math.max(0, Math.floor(ms / 1000))
  const d = Math.floor(s / 86400); s -= d * 86400
  const h = Math.floor(s / 3600); s -= h * 3600
  const m = Math.floor(s / 60); s -= m * 60
  if (d) return `${d}d ${h}h ${m}m`
  if (h) return `${h}h ${m}m ${s}s`
  if (m) return `${m}m ${s}s`
  return `${s}s`
}
```

`desktop/src/renderer/env.d.ts`:

```ts
import type { Api } from '../shared/types'

declare global {
  interface Window {
    api: Api
  }
}
export {}
```

`desktop/src/renderer/api.ts`:

```ts
import type { Api } from '../shared/types'

export const api: Api = window.api
```

`desktop/src/renderer/index.css`:

```css
@tailwind base;
@tailwind components;
@tailwind utilities;

@layer components {
  .input { @apply w-full rounded-md border border-slate-700 bg-slate-900 px-3 py-1.5 text-sm text-slate-100 outline-none focus:border-cyan-500; }
  .btn { @apply inline-flex items-center gap-1 rounded-md px-3 py-1.5 text-sm font-medium transition disabled:cursor-not-allowed disabled:opacity-40; }
  .btn-primary { @apply btn bg-cyan-600 text-white hover:bg-cyan-500; }
  .btn-success { @apply btn bg-emerald-600 text-white hover:bg-emerald-500; }
  .btn-danger { @apply btn bg-rose-600 text-white hover:bg-rose-500; }
  .btn-ghost { @apply btn border border-slate-700 text-slate-200 hover:bg-slate-800; }
  .btn-xs { @apply px-2 py-1 text-xs; }
  .card { @apply rounded-lg border border-slate-800 bg-slate-900/60 p-5; }
  .label { @apply mb-1 block text-xs font-medium uppercase tracking-wide text-slate-400; }
}
```

Run: `npx vitest run tests/format.test.ts` — PASS.

- [ ] **Step 3: Components**

`desktop/src/renderer/components/Toast.tsx`:

```tsx
import { createContext, useCallback, useContext, useState, type ReactNode } from 'react'
import type { Result } from '../../shared/types'

type Notify = (r: Result<unknown>, okMsg?: string) => void
const Ctx = createContext<Notify>(() => {})

interface Item { id: number; ok: boolean; text: string }

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Item[]>([])
  const notify = useCallback<Notify>((r, okMsg) => {
    const text = r.ok ? okMsg : (r.errors?.length ? r.errors : ['Lỗi không rõ']).join('\n')
    if (!text) return
    const id = Date.now() + Math.random()
    setItems(x => [...x, { id, ok: r.ok, text }])
    setTimeout(() => setItems(x => x.filter(i => i.id !== id)), r.ok ? 3000 : 8000)
  }, [])
  return (
    <Ctx.Provider value={notify}>
      {children}
      <div className="fixed bottom-4 right-4 z-50 space-y-2">
        {items.map(i => (
          <div key={i.id} className={`max-w-md whitespace-pre-line rounded-md px-4 py-2 text-sm text-white shadow-lg ${i.ok ? 'bg-emerald-600' : 'bg-rose-600'}`}>
            {i.text}
          </div>
        ))}
      </div>
    </Ctx.Provider>
  )
}

export const useNotify = (): Notify => useContext(Ctx)
```

`desktop/src/renderer/components/StatusBadge.tsx`:

```tsx
import type { ProcState, ProcStatus } from '../../shared/types'

const LABEL: Record<ProcState, string> = {
  stopped: 'Đã dừng', starting: 'Đang khởi động', running: 'Đang chạy',
  stopping: 'Đang dừng', crashed: 'Lỗi', external: 'Chạy ngoài app',
}
const COLOR: Record<ProcState, string> = {
  stopped: 'bg-slate-500', starting: 'bg-amber-400 animate-pulse', running: 'bg-emerald-500',
  stopping: 'bg-amber-400 animate-pulse', crashed: 'bg-rose-500', external: 'bg-sky-500',
}

export function StatusBadge({ status }: { status?: ProcStatus }) {
  const st = status?.state ?? 'stopped'
  return (
    <span className="inline-flex flex-col">
      <span className="inline-flex items-center gap-2 text-sm">
        <span className={`h-2.5 w-2.5 rounded-full ${COLOR[st]}`} />
        {LABEL[st]}
        {status?.unhealthy && <span className="text-xs text-rose-400">(không phản hồi)</span>}
      </span>
      {status?.message && <span className="mt-0.5 text-xs text-amber-300">{status.message}</span>}
    </span>
  )
}

export const isActiveState = (s?: ProcStatus): boolean =>
  !!s && (s.state === 'starting' || s.state === 'running' || s.state === 'stopping' || s.state === 'external')
```

`desktop/src/renderer/components/Field.tsx`:

```tsx
import type { ReactNode } from 'react'

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="block">
      <span className="label">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-slate-500">{hint}</span>}
    </label>
  )
}

export function Check({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="inline-flex items-center gap-2 text-sm">
      <input type="checkbox" className="h-4 w-4 accent-cyan-500" checked={checked} onChange={e => onChange(e.target.checked)} />
      {label}
    </label>
  )
}
```

`desktop/src/renderer/components/KeyValueEditor.tsx`:

```tsx
import { useState } from 'react'

type Row = [string, string]

export function KeyValueEditor({ value, onChange, prefix }: { value: Record<string, string>; onChange: (v: Record<string, string>) => void; prefix: 'FC' | 'FM' }) {
  const [rows, setRows] = useState<Row[]>(() => Object.entries(value))
  const commit = (r: Row[]) => {
    setRows(r)
    onChange(Object.fromEntries(r.filter(([k]) => k.trim()).map(([k, v]) => [k.trim(), v])))
  }
  return (
    <div className="space-y-2">
      {rows.map(([k, v], i) => (
        <div key={i} className="flex gap-2">
          <input className="input font-mono" placeholder={`${prefix}_TEN_BIEN`} value={k}
            onChange={e => commit(rows.map((r, j) => (j === i ? [e.target.value.toUpperCase(), r[1]] : r)))} />
          <input className="input font-mono" placeholder="giá trị" value={v}
            onChange={e => commit(rows.map((r, j) => (j === i ? [r[0], e.target.value] : r)))} />
          <button type="button" className="btn-ghost btn-xs" onClick={() => commit(rows.filter((_, j) => j !== i))}>✕</button>
        </div>
      ))}
      <button type="button" className="btn-ghost btn-xs" onClick={() => setRows([...rows, ['', '']])}>+ Thêm biến</button>
    </div>
  )
}
```

`desktop/src/renderer/components/Modal.tsx`:

```tsx
import type { ReactNode } from 'react'

export function Modal({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  return (
    <div className="fixed inset-0 z-40 flex items-start justify-center overflow-auto bg-black/60 p-8" onMouseDown={onClose}>
      <div className={`card w-full ${wide ? 'max-w-4xl' : 'max-w-2xl'} bg-slate-900`} onMouseDown={e => e.stopPropagation()}>
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-lg font-semibold">{title}</h2>
          <button className="btn-ghost btn-xs" onClick={onClose}>✕</button>
        </div>
        {children}
      </div>
    </div>
  )
}
```

`desktop/src/renderer/components/LogPanel.tsx`:

```tsx
import { useEffect, useRef, useState } from 'react'
import { api } from '../api'

const MAX = 2000

export function LogPanel({ logKey, title, onClose }: { logKey: string; title: string; onClose: () => void }) {
  const [lines, setLines] = useState<string[]>([])
  const [follow, setFollow] = useState(true)
  const ref = useRef<HTMLPreElement>(null)

  useEffect(() => {
    let alive = true
    setLines([])
    api.getLogs(logKey).then(l => { if (alive) setLines(l) })
    const off = api.onLog((k, l) => {
      if (k !== logKey) return
      setLines(prev => {
        const next = prev.concat(l)
        return next.length > MAX ? next.slice(-MAX) : next
      })
    })
    return () => { alive = false; off() }
  }, [logKey])

  useEffect(() => {
    if (follow && ref.current) ref.current.scrollTop = ref.current.scrollHeight
  }, [lines, follow])

  return (
    <div className="fixed inset-x-0 bottom-0 z-30 flex h-[42vh] flex-col border-t border-slate-700 bg-slate-950">
      <div className="flex items-center gap-3 border-b border-slate-800 px-4 py-2 text-sm">
        <b>Log: {title}</b>
        <label className="inline-flex items-center gap-1 text-xs">
          <input type="checkbox" checked={follow} onChange={e => setFollow(e.target.checked)} /> Tự cuộn
        </label>
        <button className="btn-ghost btn-xs" onClick={async () => { await api.clearLogs(logKey); setLines([]) }}>Xoá màn hình</button>
        <button className="btn-ghost btn-xs" onClick={() => api.openLogFile(logKey)}>Mở file log</button>
        <button className="btn-ghost btn-xs ml-auto" onClick={onClose}>Đóng ✕</button>
      </div>
      <pre ref={ref} className="flex-1 overflow-auto whitespace-pre-wrap px-4 py-2 font-mono text-xs text-slate-300">
        {lines.length ? lines.join('\n') : 'Chưa có log.'}
      </pre>
    </div>
  )
}
```

`desktop/src/renderer/components/InstanceForm.tsx`:

```tsx
import { useState, type ChangeEvent } from 'react'
import type { Instance } from '../../shared/types'
import { api } from '../api'
import { Check, Field } from './Field'
import { KeyValueEditor } from './KeyValueEditor'
import { Modal } from './Modal'

export function InstanceForm({ initial, originalId, onClose }: { initial: Instance; originalId: string | null; onClose: () => void }) {
  const [f, setF] = useState<Instance>(initial)
  const [errors, setErrors] = useState<string[]>([])
  const set = <K extends keyof Instance>(k: K, v: Instance[K]) => setF(x => ({ ...x, [k]: v }))
  const num = (k: 'port' | 'cdpPort' | 'clearDataInterval') => (e: ChangeEvent<HTMLInputElement>) => set(k, Number(e.target.value))

  const save = async () => {
    const r = await api.saveInstance(f, originalId)
    if (r.ok) onClose()
    else setErrors(r.errors ?? ['Lỗi không rõ'])
  }

  return (
    <Modal title={originalId ? `Sửa instance ${originalId}` : 'Thêm instance'} onClose={onClose}>
      <div className="grid grid-cols-2 gap-4">
        <Field label="ID"><input className="input" value={f.id} onChange={e => set('id', e.target.value.trim())} /></Field>
        <Field label="Tên"><input className="input" value={f.name} onChange={e => set('name', e.target.value)} /></Field>
        <Field label="Port API"><input className="input" type="number" value={f.port} onChange={num('port')} /></Field>
        <Field label="CDP port (Chrome)"><input className="input" type="number" value={f.cdpPort} onChange={num('cdpPort')} /></Field>
        <Field label="Thư mục profile" hint="Tương đối với thư mục dữ liệu"><input className="input" value={f.profileDir} onChange={e => set('profileDir', e.target.value)} /></Field>
        <Field label="File DB" hint="Tương đối với thư mục dữ liệu"><input className="input" value={f.dbPath} onChange={e => set('dbPath', e.target.value)} /></Field>
        <Field label="Hostname (Cloudflare Tunnel)" hint="Để trống nếu không public"><input className="input" value={f.hostname} placeholder="captcha01.example.com" onChange={e => set('hostname', e.target.value.trim())} /></Field>
        <Field label="Xoá dữ liệu Chrome mỗi (phút)" hint="FC_CLEAR_DATA_INTERVAL, 0 = tắt"><input className="input" type="number" min={0} value={f.clearDataInterval} onChange={num('clearDataInterval')} /></Field>
      </div>
      <div className="mt-4 flex gap-6">
        <Check label="Dùng mint-service chung" checked={f.useMint} onChange={v => set('useMint', v)} />
        <Check label="Bật khi Start all" checked={f.autoStart} onChange={v => set('autoStart', v)} />
      </div>
      <div className="mt-4">
        <span className="label">Biến môi trường thêm (FC_…)</span>
        <KeyValueEditor prefix="FC" value={f.extraEnv} onChange={v => set('extraEnv', v)} />
      </div>
      {errors.length > 0 && (
        <ul className="mt-4 list-disc space-y-1 rounded-md bg-rose-950/60 p-3 pl-7 text-sm text-rose-300">
          {errors.map(e => <li key={e}>{e}</li>)}
        </ul>
      )}
      <div className="mt-6 flex justify-end gap-2">
        <button className="btn-ghost" onClick={onClose}>Huỷ</button>
        <button className="btn-primary" onClick={save}>Lưu</button>
      </div>
    </Modal>
  )
}
```

- [ ] **Step 4: Hook + pages**

`desktop/src/renderer/useAppState.ts`:

```ts
import { useCallback, useEffect, useState } from 'react'
import type { AppState } from '../shared/types'
import { api } from './api'

export function useAppState() {
  const [state, setState] = useState<AppState | null>(null)
  const refresh = useCallback(async () => setState(await api.getState()), [])
  useEffect(() => {
    void refresh()
    const offStatus = api.onStatus(s => setState(prev => (prev ? { ...prev, statuses: { ...prev.statuses, [s.key]: s } } : prev)))
    const offState = api.onStateChanged(() => void refresh())
    return () => { offStatus(); offState() }
  }, [refresh])
  return { state, refresh }
}

export function useNow(ms: number): number {
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), ms)
    return () => clearInterval(t)
  }, [ms])
  return now
}
```

`desktop/src/renderer/pages/SetupScreen.tsx`:

```tsx
import { useState } from 'react'
import type { AppState } from '../../shared/types'
import { api } from '../api'
import { useNotify } from '../components/Toast'

export function SetupScreen({ state }: { state: AppState }) {
  const notify = useNotify()
  const [dir, setDir] = useState(state.defaultDataDir)
  const save = async () => notify(await api.saveSettings({ ...state.settings, dataDir: dir }))
  return (
    <div className="flex h-screen items-center justify-center p-8">
      <div className="card w-full max-w-xl space-y-4">
        <h1 className="text-xl font-semibold">Chào mừng tới FlowCaptcha Manager</h1>
        <p className="text-sm text-slate-400">
          Chọn thư mục dữ liệu — nơi lưu profile Chrome, database và log của các instance. Profile Chrome khá nặng,
          nên đặt ở ổ còn nhiều chỗ trống. Có thể trỏ vào thư mục <code>backend</code> cũ để dùng lại profile và DB đang có.
        </p>
        <div className="flex gap-2">
          <input className="input font-mono" value={dir} onChange={e => setDir(e.target.value)} />
          <button className="btn-ghost" onClick={async () => { const d = await api.chooseDirectory(dir); if (d) setDir(d) }}>Chọn…</button>
        </div>
        <button className="btn-primary" onClick={save}>Bắt đầu</button>
      </div>
    </div>
  )
}
```

`desktop/src/renderer/pages/InstancesPage.tsx`:

```tsx
import { Fragment, useState } from 'react'
import type { AppState, Instance, Result } from '../../shared/types'
import { instKey } from '../../shared/types'
import { api } from '../api'
import { fmtUptime } from '../format'
import { useNow } from '../useAppState'
import { InstanceForm } from '../components/InstanceForm'
import { Modal } from '../components/Modal'
import { StatusBadge, isActiveState } from '../components/StatusBadge'
import { useNotify } from '../components/Toast'

export function InstancesPage({ state, onLogs }: { state: AppState; onLogs: (key: string, title: string) => void }) {
  const notify = useNotify()
  const now = useNow(1000)
  const [editing, setEditing] = useState<{ inst: Instance; originalId: string | null } | null>(null)
  const [ready, setReady] = useState<{ name: string; body: unknown } | null>(null)
  const [busy, setBusy] = useState<string | null>(null)

  const run = async (label: string, p: () => Promise<Result<unknown>>, okMsg?: string) => {
    setBusy(label)
    try { notify(await p(), okMsg) } finally { setBusy(null) }
  }

  const checkReady = async (inst: Instance) => {
    setBusy(`ready:${inst.id}`)
    try {
      const r = await api.checkReady(inst.id)
      if (r.value !== undefined) setReady({ name: inst.name, body: r.value })
      else notify(r)
    } finally { setBusy(null) }
  }

  const remove = async (inst: Instance) => {
    if (!confirm(`Xoá cấu hình instance "${inst.name}"?\nProfile Chrome và DB không bị xoá.`)) return
    notify(await api.deleteInstance(inst.id), 'Đã xoá')
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2">
        <h1 className="mr-auto text-xl font-semibold">Instances</h1>
        <button className="btn-success" disabled={!!busy} onClick={() => run('all', () => api.startAll(), 'Đã gửi lệnh Start all')}>▶ Start all</button>
        <button className="btn-ghost" disabled={!!busy} onClick={() => run('all', () => api.stopAll(), 'Đã dừng tất cả')}>■ Stop all</button>
        <button className="btn-primary" onClick={async () => setEditing({ inst: await api.suggestInstance(), originalId: null })}>+ Thêm instance</button>
      </div>

      {!state.detected.backendFound && (
        <div className="rounded-md bg-rose-950/60 p-3 text-sm text-rose-300">Không tìm thấy backend: <code>{state.detected.backend}</code></div>
      )}

      {state.instances.length === 0 ? (
        <div className="card text-center text-slate-400">Chưa có instance nào. Bấm “Thêm instance” để tạo.</div>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-slate-800">
          <table className="w-full text-sm">
            <thead className="bg-slate-900 text-left text-xs uppercase text-slate-400">
              <tr>
                <th className="px-3 py-2">Trạng thái</th><th className="px-3 py-2">Tên</th><th className="px-3 py-2">Port</th>
                <th className="px-3 py-2">CDP</th><th className="px-3 py-2">Profile</th><th className="px-3 py-2">Hostname</th>
                <th className="px-3 py-2">Chrome</th><th className="px-3 py-2">Uptime</th><th className="px-3 py-2">Thao tác</th>
              </tr>
            </thead>
            <tbody>
              {state.instances.map(inst => {
                const key = instKey(inst.id)
                const st = state.statuses[key]
                const active = isActiveState(st)
                const b = busy?.endsWith(inst.id) ?? false
                return (
                  <Fragment key={inst.id}>
                    <tr className="border-t border-slate-800 align-top hover:bg-slate-900/50">
                      <td className="px-3 py-2"><StatusBadge status={st} />{st?.pid && <div className="text-xs text-slate-500">PID {st.pid}</div>}</td>
                      <td className="px-3 py-2 font-medium">{inst.name}<div className="text-xs text-slate-500">#{inst.id}{inst.useMint ? ' · mint' : ''}</div></td>
                      <td className="px-3 py-2 font-mono">{inst.port}</td>
                      <td className="px-3 py-2 font-mono">{inst.cdpPort}</td>
                      <td className="px-3 py-2 font-mono text-xs">{inst.profileDir}</td>
                      <td className="px-3 py-2 text-xs">{inst.hostname || '—'}</td>
                      <td className="px-3 py-2 text-xs">{st?.chromeOpen ? <span className="text-emerald-400">Đang mở</span> : '—'}</td>
                      <td className="px-3 py-2 text-xs">{st?.startedAt && active ? fmtUptime(now - st.startedAt) : '—'}</td>
                      <td className="px-3 py-2">
                        <div className="flex flex-wrap gap-1">
                          {active
                            ? <button className="btn-danger btn-xs" disabled={b} onClick={() => run(`stop:${inst.id}`, () => api.stopInstance(inst.id))}>Stop</button>
                            : <button className="btn-success btn-xs" disabled={b} onClick={() => run(`start:${inst.id}`, () => api.startInstance(inst.id))}>Start</button>}
                          <button className="btn-ghost btn-xs" disabled={b} onClick={() => run(`restart:${inst.id}`, () => api.restartInstance(inst.id))}>Restart</button>
                          <button className="btn-ghost btn-xs" onClick={() => run(`chrome:${inst.id}`, () => api.openChrome(inst.id, false))}>Mở Chrome</button>
                          <button className="btn-ghost btn-xs" title="Đăng nhập Google rồi vào một project bất kỳ" onClick={() => run(`login:${inst.id}`, () => api.openChrome(inst.id, true), 'Đăng nhập Flow rồi vào một project bất kỳ, sau đó đóng cửa sổ')}>Đăng nhập</button>
                          <button className="btn-ghost btn-xs" disabled={b || !active} onClick={() => checkReady(inst)}>{busy === `ready:${inst.id}` ? 'Đang kiểm tra…' : 'Kiểm tra ready'}</button>
                          <button className="btn-ghost btn-xs" disabled={!active} onClick={() => run(`ui:${inst.id}`, () => api.openUi(inst.id))}>/ui</button>
                          <button className="btn-ghost btn-xs" onClick={() => onLogs(key, inst.name)}>Log</button>
                          <button className="btn-ghost btn-xs" onClick={() => setEditing({ inst, originalId: inst.id })}>Sửa</button>
                          <button className="btn-ghost btn-xs" disabled={active} onClick={() => remove(inst)}>Xoá</button>
                        </div>
                      </td>
                    </tr>
                    {st?.state === 'crashed' && st.lastLines?.length ? (
                      <tr className="bg-rose-950/30">
                        <td colSpan={9} className="px-3 py-2">
                          <pre className="max-h-40 overflow-auto whitespace-pre-wrap font-mono text-xs text-rose-300">{st.lastLines.join('\n')}</pre>
                        </td>
                      </tr>
                    ) : null}
                  </Fragment>
                )
              })}
            </tbody>
          </table>
        </div>
      )}

      {editing && <InstanceForm initial={editing.inst} originalId={editing.originalId} onClose={() => setEditing(null)} />}
      {ready && (
        <Modal title={`Kiểm tra ready — ${ready.name}`} onClose={() => setReady(null)} wide>
          <pre className="max-h-[60vh] overflow-auto rounded-md bg-slate-950 p-3 font-mono text-xs">{JSON.stringify(ready.body, null, 2)}</pre>
        </Modal>
      )}
    </div>
  )
}
```

`desktop/src/renderer/pages/MintPage.tsx`:

```tsx
import { useEffect, useState } from 'react'
import type { AppState, MintSettings } from '../../shared/types'
import { api } from '../api'
import { Check, Field } from '../components/Field'
import { KeyValueEditor } from '../components/KeyValueEditor'
import { StatusBadge, isActiveState } from '../components/StatusBadge'
import { useNotify } from '../components/Toast'

export function MintPage({ state, onLogs }: { state: AppState; onLogs: (key: string, title: string) => void }) {
  const notify = useNotify()
  const [f, setF] = useState<MintSettings>(state.settings.mint)
  useEffect(() => setF(state.settings.mint), [state.settings.mint])
  const set = <K extends keyof MintSettings>(k: K, v: MintSettings[K]) => setF(x => ({ ...x, [k]: v }))
  const st = state.statuses['mint']
  const login = state.statuses['mint-login']
  const active = isActiveState(st)
  const slots = f.profiles.split(',').map(s => s.trim()).filter(Boolean)

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2">
        <h1 className="mr-auto text-xl font-semibold">Mint-service</h1>
        <StatusBadge status={st} />
        {active
          ? <button className="btn-danger" onClick={async () => notify(await api.stopMint())}>Stop</button>
          : <button className="btn-success" onClick={async () => notify(await api.startMint())}>Start</button>}
        <button className="btn-ghost" onClick={() => onLogs('mint', 'Mint-service')}>Log</button>
      </div>

      <div className="card space-y-4">
        <div className="grid grid-cols-3 gap-4">
          <Field label="Port"><input className="input" type="number" value={f.port} onChange={e => set('port', Number(e.target.value))} /></Field>
          <Field label="CDP port gốc" hint="Slot i dùng port gốc + i - 1"><input className="input" type="number" value={f.baseCdpPort} onChange={e => set('baseCdpPort', Number(e.target.value))} /></Field>
          <Field label="Xoá dữ liệu mỗi (phút)" hint="0 = tắt"><input className="input" type="number" min={0} value={f.clearIntervalMin} onChange={e => set('clearIntervalMin', Number(e.target.value))} /></Field>
        </div>
        <Field label="Profiles (FM_PROFILES)" hint='Cách nhau dấu phẩy; hậu tố ":headed" / ":headless" cho từng profile. Token video chỉ ổn với headed.'>
          <input className="input font-mono" value={f.profiles} onChange={e => set('profiles', e.target.value)} />
        </Field>
        <div className="flex gap-6">
          <Check label="Bật cùng Start all" checked={f.enabled} onChange={v => set('enabled', v)} />
          <Check label="Mặc định headless" checked={f.headless} onChange={v => set('headless', v)} />
        </div>
        <div>
          <span className="label">Biến môi trường thêm (FM_…)</span>
          <KeyValueEditor prefix="FM" value={f.extraEnv} onChange={v => set('extraEnv', v)} />
        </div>
        <div className="flex justify-end">
          <button className="btn-primary" onClick={async () => notify(await api.saveSettings({ ...state.settings, mint: f }), 'Đã lưu — restart mint để áp dụng')}>Lưu cấu hình</button>
        </div>
      </div>

      <div className="card space-y-3">
        <h2 className="font-semibold">Đăng nhập profile mint</h2>
        <p className="text-sm text-slate-400">Chỉ làm được khi mint-service đã dừng. Đăng nhập Google Flow, mở một project, rồi đóng cửa sổ.</p>
        <div className="flex flex-wrap items-center gap-2">
          {slots.map((s, i) => (
            <button key={s} className="btn-ghost" disabled={active || isActiveState(login)} onClick={async () => notify(await api.mintLogin(i + 1))}>
              Slot {i + 1}: {s}
            </button>
          ))}
          <span className="ml-2"><StatusBadge status={login} /></span>
          <button className="btn-ghost btn-xs" onClick={() => onLogs('mint-login', 'Đăng nhập mint')}>Log</button>
        </div>
      </div>
    </div>
  )
}
```

`desktop/src/renderer/pages/TunnelPage.tsx`:

```tsx
import { useEffect, useState } from 'react'
import type { AppState, TunnelSettings } from '../../shared/types'
import { api } from '../api'
import { Check, Field } from '../components/Field'
import { StatusBadge, isActiveState } from '../components/StatusBadge'
import { useNotify } from '../components/Toast'

export function TunnelPage({ state, onLogs }: { state: AppState; onLogs: (key: string, title: string) => void }) {
  const notify = useNotify()
  const [f, setF] = useState<TunnelSettings>(state.settings.tunnel)
  const [preview, setPreview] = useState<string | null>(null)
  useEffect(() => setF(state.settings.tunnel), [state.settings.tunnel])
  const set = <K extends keyof TunnelSettings>(k: K, v: TunnelSettings[K]) => setF(x => ({ ...x, [k]: v }))
  const st = state.statuses['tunnel']
  const active = isActiveState(st)
  const save = async () => notify(await api.saveSettings({ ...state.settings, tunnel: f }), 'Đã lưu')

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2">
        <h1 className="mr-auto text-xl font-semibold">Cloudflare Tunnel</h1>
        <StatusBadge status={st} />
        {active
          ? <button className="btn-danger" onClick={async () => notify(await api.stopTunnel())}>Stop</button>
          : <button className="btn-success" onClick={async () => notify(await api.startTunnel())}>Start</button>}
        <button className="btn-ghost" onClick={() => onLogs('tunnel', 'Cloudflare Tunnel')}>Log</button>
      </div>
      {!state.detected.cloudflaredPath && (
        <div className="rounded-md bg-amber-950/60 p-3 text-sm text-amber-300">Không tìm thấy cloudflared.exe — cài cloudflared hoặc đặt đường dẫn trong Settings.</div>
      )}
      <div className="card space-y-4">
        <Field label="Tunnel ID"><input className="input font-mono" value={f.tunnelId} onChange={e => set('tunnelId', e.target.value.trim())} /></Field>
        <Field label="File credentials (.json)">
          <div className="flex gap-2">
            <input className="input font-mono" value={f.credentialsFile} onChange={e => set('credentialsFile', e.target.value)} />
            <button className="btn-ghost" onClick={async () => { const p = await api.chooseFile(f.credentialsFile); if (p) set('credentialsFile', p) }}>Chọn…</button>
          </div>
        </Field>
        <Field label="Protocol">
          <select className="input" value={f.protocol} onChange={e => set('protocol', e.target.value as TunnelSettings['protocol'])}>
            <option value="http2">http2</option>
            <option value="quic">quic</option>
          </select>
        </Field>
        <Check label="Bật cùng Start all" checked={f.enabled} onChange={v => set('enabled', v)} />
        <p className="text-sm text-slate-400">Ingress được sinh từ các instance có hostname. Sửa hostname ở trang Instances.</p>
        <div className="flex justify-end gap-2">
          <button className="btn-ghost" onClick={async () => { await save(); const r = await api.previewTunnel(); setPreview(r.value ?? '') }}>Xem trước YAML</button>
          <button className="btn-primary" onClick={save}>Lưu cấu hình</button>
        </div>
        {preview !== null && <pre className="overflow-auto rounded-md bg-slate-950 p-3 font-mono text-xs">{preview}</pre>}
      </div>
    </div>
  )
}
```

`desktop/src/renderer/pages/SettingsPage.tsx`:

```tsx
import { useEffect, useState } from 'react'
import type { AppState, Settings } from '../../shared/types'
import { api } from '../api'
import { Check, Field } from '../components/Field'
import { useNotify } from '../components/Toast'

export function SettingsPage({ state }: { state: AppState }) {
  const notify = useNotify()
  const [f, setF] = useState<Settings>(state.settings)
  useEffect(() => setF(state.settings), [state.settings])
  const set = <K extends keyof Settings>(k: K, v: Settings[K]) => setF(x => ({ ...x, [k]: v }))
  const pick = (k: 'browserPath' | 'cloudflaredPath') => async () => { const p = await api.chooseFile(f[k]); if (p) set(k, p) }

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">Settings</h1>
      <div className="card space-y-4">
        <Field label="Thư mục dữ liệu" hint="Profile Chrome, DB, log. Chỉ đổi được khi mọi process đã dừng.">
          <div className="flex gap-2">
            <input className="input font-mono" value={f.dataDir} onChange={e => set('dataDir', e.target.value)} />
            <button className="btn-ghost" onClick={async () => { const d = await api.chooseDirectory(f.dataDir); if (d) set('dataDir', d) }}>Chọn…</button>
          </div>
        </Field>
        <Field label="Trình duyệt (Chrome/Edge)" hint={`Để trống = tự dò. Đang dùng: ${state.detected.browserPath || 'không tìm thấy'}`}>
          <div className="flex gap-2">
            <input className="input font-mono" value={f.browserPath} placeholder="Tự dò" onChange={e => set('browserPath', e.target.value)} />
            <button className="btn-ghost" onClick={pick('browserPath')}>Chọn…</button>
          </div>
        </Field>
        <Field label="cloudflared.exe" hint={`Để trống = tự dò. Đang dùng: ${state.detected.cloudflaredPath || 'không tìm thấy'}`}>
          <div className="flex gap-2">
            <input className="input font-mono" value={f.cloudflaredPath} placeholder="Tự dò" onChange={e => set('cloudflaredPath', e.target.value)} />
            <button className="btn-ghost" onClick={pick('cloudflaredPath')}>Chọn…</button>
          </div>
        </Field>
        <Check label="Tự Start all khi mở app" checked={f.startAllOnLaunch} onChange={v => set('startAllOnLaunch', v)} />
        <div className="flex justify-end">
          <button className="btn-primary" onClick={async () => notify(await api.saveSettings(f), 'Đã lưu')}>Lưu</button>
        </div>
      </div>
      <div className="card text-sm text-slate-400">
        <div>Phiên bản app: {state.version}</div>
        <div>Backend: <code>{state.detected.backend}</code> {state.detected.backendFound ? '✓' : '(không tìm thấy)'}</div>
      </div>
    </div>
  )
}
```

`desktop/src/renderer/App.tsx`:

```tsx
import { useState } from 'react'
import { LogPanel } from './components/LogPanel'
import { InstancesPage } from './pages/InstancesPage'
import { MintPage } from './pages/MintPage'
import { SettingsPage } from './pages/SettingsPage'
import { SetupScreen } from './pages/SetupScreen'
import { TunnelPage } from './pages/TunnelPage'
import { useAppState } from './useAppState'

type Page = 'instances' | 'mint' | 'tunnel' | 'settings'
const NAV: [Page, string][] = [['instances', 'Instances'], ['mint', 'Mint-service'], ['tunnel', 'Tunnel'], ['settings', 'Settings']]

export default function App() {
  const { state } = useAppState()
  const [page, setPage] = useState<Page>('instances')
  const [log, setLog] = useState<{ key: string; title: string } | null>(null)
  const onLogs = (key: string, title: string) => setLog({ key, title })

  if (!state) return <div className="p-8 text-slate-400">Đang tải…</div>
  if (state.needsSetup) return <SetupScreen state={state} />

  return (
    <div className="flex h-screen">
      <nav className="flex w-52 shrink-0 flex-col gap-1 border-r border-slate-800 bg-slate-900 p-3">
        <div className="mb-4 px-2 text-sm font-semibold text-cyan-400">FlowCaptcha Manager</div>
        {NAV.map(([p, label]) => (
          <button key={p} onClick={() => setPage(p)}
            className={`rounded-md px-3 py-2 text-left text-sm ${page === p ? 'bg-slate-800 text-white' : 'text-slate-400 hover:bg-slate-800/60'}`}>
            {label}
          </button>
        ))}
        <div className="mt-auto px-2 text-xs text-slate-500">v{state.version}</div>
      </nav>
      <main className={`flex-1 overflow-auto p-6 ${log ? 'pb-[44vh]' : ''}`}>
        {page === 'instances' && <InstancesPage state={state} onLogs={onLogs} />}
        {page === 'mint' && <MintPage state={state} onLogs={onLogs} />}
        {page === 'tunnel' && <TunnelPage state={state} onLogs={onLogs} />}
        {page === 'settings' && <SettingsPage state={state} />}
      </main>
      {log && <LogPanel logKey={log.key} title={log.title} onClose={() => setLog(null)} />}
    </div>
  )
}
```

`desktop/src/renderer/main.tsx`:

```tsx
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import { ToastProvider } from './components/Toast'
import './index.css'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ToastProvider>
      <App />
    </ToastProvider>
  </StrictMode>,
)
```

- [ ] **Step 5: Typecheck + test + build** — Run: `npm run typecheck; npx vitest run; npm run build` — Expected: không lỗi, test PASS.

- [ ] **Step 6: Chạy dev và kiểm tay luồng chính**

Run: `npm run dev` (dùng `backend/dist/...exe` từ Task 1).
Kiểm: (1) màn Setup → chọn thư mục tạm → vào Instances; (2) "Thêm instance" → gợi ý 01/8899/19284 → đổi port sang 8999, CDP 29284 → Lưu; (3) Start → "Đang khởi động" → "Đang chạy"; (4) Log hiện dòng uvicorn; (5) Sửa port khi đang chạy → báo lỗi khoá; (6) Stop → "Đã dừng"; (7) trang Tunnel → "Xem trước YAML"; (8) đóng cửa sổ → ẩn xuống tray; tray → Thoát.
Chụp màn hình trang Instances khi đang chạy để báo cáo.

- [ ] **Step 7: Gom thay đổi** — `git add desktop/src/renderer desktop/tests/format.test.ts`

---

### Task 10: Đóng gói release (NSIS + portable) + tài liệu

**Files:**
- Create: `desktop/electron-builder.yml`
- Modify: `setup.md` (thêm mục "App quản lý — FlowCaptcha Manager" ngay sau mục "Paths")

**Interfaces:**
- Consumes: `backend/dist/flowcaptcha-backend/` (Task 1), `out/` (Task 8–9), `build/icon.png`.
- Produces: `desktop/release/FlowCaptcha Manager Setup 1.0.0.exe`, `desktop/release/FlowCaptcha Manager 1.0.0 Portable.exe`.

- [ ] **Step 1: `desktop/electron-builder.yml`**

```yaml
appId: top.autosdvn.flowcaptcha-manager
productName: FlowCaptcha Manager
copyright: Copyright © 2026 dinhvanvu94
directories:
  output: release
  buildResources: build
files:
  - out/**
  - package.json
extraResources:
  - from: ../backend/dist/flowcaptcha-backend
    to: backend
  - from: build/icon.png
    to: icon.png
asar: true
win:
  icon: build/icon.png
  target:
    - target: nsis
      arch: [x64]
    - target: portable
      arch: [x64]
nsis:
  oneClick: false
  perMachine: false
  allowToChangeInstallationDirectory: true
  createDesktopShortcut: true
  createStartMenuShortcut: true
  artifactName: ${productName} Setup ${version}.${ext}
portable:
  artifactName: ${productName} ${version} Portable.${ext}
```

- [ ] **Step 2: Build release**

Run: `cd desktop; npm run release`
Expected: build backend OK, typecheck OK, `electron-builder` ra 2 file trong `desktop/release/`.
Nếu lỗi `Cannot create symbolic link` khi giải nén `winCodeSign` (máy không bật Developer Mode): thêm vào `win:` dòng `signAndEditExecutable: false` rồi chạy lại `npm run dist` (exe sẽ không được nhúng icon/version — ghi chú lại trong báo cáo).

- [ ] **Step 3: Kiểm tra artifact**

Run (PowerShell): `Get-ChildItem desktop\release\*.exe | Select-Object Name, @{n='MB';e={[math]::Round($_.Length/1MB,1)}}`
Expected: `FlowCaptcha Manager Setup 1.0.0.exe` và `FlowCaptcha Manager 1.0.0 Portable.exe`, mỗi file vài chục tới ~200MB.
Run: `powershell -File desktop\scripts\smoke-backend.ps1 -Exe "desktop\release\win-unpacked\resources\backend\flowcaptcha-backend.exe"` — Expected: `SMOKE OK` (backend trong gói chạy được).

- [ ] **Step 4: Smoke bản cài đặt**

Cài `Setup.exe` vào thư mục mới (vd `%TEMP%\fcm-install`), mở app, lặp luồng Task 9 Step 6 (1)–(6) với một thư mục dữ liệu tạm. Chạy bản Portable, lặp (2)–(6); khi Thoát lúc instance đang chạy chỉ có 2 nút "Dừng tất cả rồi thoát / Huỷ". Với bản cài: Thoát → "Thoát nhưng để chạy" → mở lại app → instance hiện "Chạy ngoài app" → Stop được. Ghi kết quả từng bước vào báo cáo.

- [ ] **Step 5: Thêm mục vào `setup.md`** (sau bảng Paths)

```markdown
## App quản lý — FlowCaptcha Manager

App desktop (Electron) thay cho các lệnh bên dưới: tạo / bật / tắt instance, mở Chrome đăng nhập,
xem log, mint-service và Cloudflare Tunnel. Backend Python đã đóng gói sẵn — máy mới chỉ cần Chrome
(và `cloudflared` nếu dùng tunnel).

| Việc | Lệnh |
|------|------|
| Chạy dev | `cd desktop; npm install; npm run dev` |
| Build backend exe | `cd desktop; npm run build:backend` |
| Build release (installer + portable) | `cd desktop; npm run release` → `desktop\release\` |
| Test | `cd desktop; npm test` |

- Cấu hình app: `%APPDATA%\FlowCaptchaManager\config\` (`settings.json`, `instances.json`, `pids.json`).
- Thư mục dữ liệu (profile, DB, log) chọn lúc mở lần đầu; trỏ vào `backend\` để dùng lại profile hiện có.
- Đóng cửa sổ = ẩn xuống tray. Thoát khi còn instance → chọn dừng hết hoặc để chạy (bản portable phải dừng).
- Bản không ký code: lần đầu chạy Windows SmartScreen cảnh báo → "More info" → "Run anyway".
```

- [ ] **Step 6: Gom thay đổi** — `git add desktop/electron-builder.yml setup.md`

---

## Self-Review

- **Spec coverage:** §1 mục tiêu → Task 1–10; §3 backend → Task 1; §3.2 env → Task 3; §4.1–4.3 dữ liệu, validate, gợi ý → Task 2, 4; §5 vòng đời (detached, pids.json, external, health, ready, start/stop all, tray, quit, portable, single instance) → Task 6, 7, 8; §5.1 log → Task 5, 6, 8 (batch 100ms); §6 Chrome → Task 7; §7 mint + login → Task 7, 9; §8 tunnel → Task 3, 7, 9; §9 UI → Task 9; §11 build → Task 1, 10; §12 kiểm thử → test trong từng task + smoke Task 1, 9, 10.
- **Placeholder scan:** không có TBD/TODO; các bước dự phòng (hiddenimports, `signAndEditExecutable`) nêu rõ thao tác cụ thể.
- **Type consistency:** `instKey`, `ProcStatus`, `Result`, `BackendCmd`, `HttpResult`, `ManagerDeps`, `ProcSpec` dùng cùng tên/kiểu giữa các task; `Api` khớp `METHODS` trong preload và handler trong `ipc.ts` (24 method + 3 event).
- **Review Focus:** 5 mục đều có test ở task sở hữu (Task 4, 6, 5, 7, 7).
