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

// FCM_HOME: đổi thư mục gốc (config + data mặc định), dùng khi test để không đụng %APPDATA%
const root = process.env.FCM_HOME || path.join(app.getPath('appData'), 'FlowCaptchaManager')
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
  try {
    const r = await p
    if (!r.ok) dialog.showErrorBox('FlowCaptcha Manager', (r.errors ?? []).join('\n'))
  } catch (e) {
    dialog.showErrorBox('FlowCaptcha Manager', (e as Error).message)
  }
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
      bundledCloudflared: app.isPackaged
        ? path.join(process.resourcesPath, 'cloudflared', 'cloudflared.exe')
        : path.resolve(__dirname, '../../vendor/cloudflared.exe'),
    })
    registerIpc(manager, () => win)
    // init lỗi (pids.json bị khoá, ổ đĩa...) vẫn phải mở cửa sổ — nếu không app chạy ẩn và giữ single-instance lock
    let initError: Error | null = null
    try {
      await manager.init()
    } catch (e) {
      initError = e as Error
    }
    createWindow()
    createTray()
    if (initError) dialog.showErrorBox('FlowCaptcha Manager', `Khởi tạo không hoàn tất: ${initError.message}`)
    if (manager.settings.startAllOnLaunch && manager.settings.dataDir) void reportAll(manager.startAll())
  })
}
