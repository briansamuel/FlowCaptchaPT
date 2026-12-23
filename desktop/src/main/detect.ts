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

/** Bản cài trên máy trước (giữ nguyên hành vi máy đang chạy), bản đóng gói kèm app sau cùng. */
export function cloudflaredCandidates(env: Env, bundled = ''): string[] {
  const pf = env['ProgramFiles'] ?? 'C:\\Program Files'
  const pf86 = env['ProgramFiles(x86)'] ?? 'C:\\Program Files (x86)'
  const pathDirs = (env['PATH'] ?? env['Path'] ?? '').split(';').map(s => s.trim()).filter(Boolean)
  return [
    `${pf86}\\cloudflared\\cloudflared.exe`,
    `${pf}\\cloudflared\\cloudflared.exe`,
    ...pathDirs.map(d => `${d.replace(/\\$/, '')}\\cloudflared.exe`),
    ...(bundled ? [bundled] : []),
  ]
}

/** Đường dẫn cấu hình (phải tồn tại) hoặc ứng viên đầu tiên tồn tại; '' nếu không có. */
export function resolveTool(configured: string, candidates: string[], exists: (p: string) => boolean): string {
  if (configured) return exists(configured) ? configured : ''
  return candidates.find(exists) ?? ''
}
