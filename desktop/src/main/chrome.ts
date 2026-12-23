import { spawn } from 'node:child_process'
import path from 'node:path'

export function chromeArgs(o: { dataDir: string; profileDir: string; cdpPort: number; port: number; url: string; proxyServer?: string }): string[] {
  return [
    // Cùng IP với Chrome backend bật — mở không proxy thì backend gắn vào sẽ mint bằng IP thật
    ...(o.proxyServer ? [`--proxy-server=${o.proxyServer}`] : []),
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
