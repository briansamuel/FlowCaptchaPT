import { contextBridge, ipcRenderer, type IpcRendererEvent } from 'electron'
import type { Api, ProcStatus } from '../shared/types'

const METHODS = [
  'getState', 'suggestInstance', 'saveInstance', 'deleteInstance', 'startInstance', 'stopInstance',
  'restartInstance', 'openChrome', 'checkReady', 'openUi', 'startAll', 'stopAll', 'startMint', 'stopMint',
  'mintLogin', 'startTunnel', 'stopTunnel', 'previewTunnel', 'tunnelLogin', 'tunnelCreate', 'tunnelRouteDns', 'saveSettings', 'chooseDirectory', 'chooseFile',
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
