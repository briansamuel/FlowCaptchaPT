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
