import { BrowserWindow, dialog, ipcMain, shell, type OpenDialogOptions } from 'electron'
import type { Instance, ProcStatus, Settings } from '../shared/types'
import type { Manager } from './manager'
import { safeResult } from './safe'

export function registerIpc(m: Manager, getWin: () => BrowserWindow | null): void {
  const send = (ch: string, ...args: unknown[]) => {
    const w = getWin()
    if (w && !w.isDestroyed()) w.webContents.send(ch, ...args)
  }
  const h = (name: string, fn: (...a: never[]) => unknown) =>
    ipcMain.handle(`api:${name}`, (_e, ...args) => (fn as (...a: unknown[]) => unknown)(...args))
  // Handler trả Result: exception → { ok: false, errors } để renderer hiện toast thay vì im lặng
  const r = (name: string, fn: (...a: never[]) => unknown) => h(name, safeResult(fn as (...a: unknown[]) => unknown))
  const openDialog = async (opts: OpenDialogOptions) => {
    const w = getWin()
    const r = w ? await dialog.showOpenDialog(w, opts) : await dialog.showOpenDialog(opts)
    return r.canceled ? null : r.filePaths[0]
  }

  h('getState', () => m.state())
  h('suggestInstance', () => m.suggest())
  r('saveInstance', (inst: Instance, originalId: string | null) => m.saveInstance(inst, originalId))
  r('deleteInstance', (id: string) => m.deleteInstance(id))
  r('startInstance', (id: string) => m.startInstance(id))
  r('stopInstance', (id: string) => m.stopInstance(id))
  r('restartInstance', (id: string) => m.restartInstance(id))
  r('openChrome', (id: string, login: boolean) => m.openChrome(id, login))
  r('checkReady', (id: string) => m.checkReady(id))
  r('openUi', async (id: string) => {
    const url = m.uiUrl(id)
    if (!url) return { ok: false, errors: ['Không tìm thấy instance'] }
    await shell.openExternal(url)
    return { ok: true }
  })
  r('startAll', () => m.startAll())
  r('stopAll', () => m.stopAll())
  r('startMint', () => m.startMint())
  r('stopMint', () => m.stopMint())
  r('mintLogin', (slot: number) => m.mintLogin(slot))
  r('startTunnel', () => m.startTunnel())
  r('stopTunnel', () => m.stopTunnel())
  r('previewTunnel', () => m.previewTunnel())
  r('tunnelLogin', () => m.tunnelLogin())
  r('tunnelCreate', (name: string) => m.tunnelCreate(name))
  r('tunnelRouteDns', () => m.tunnelRouteDns())
  r('saveSettings', (s: Settings) => m.saveSettings(s))
  h('chooseDirectory', (current: string) => openDialog({ defaultPath: current || undefined, properties: ['openDirectory', 'createDirectory'] }))
  h('chooseFile', (current: string) => openDialog({ defaultPath: current || undefined, properties: ['openFile'] }))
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
