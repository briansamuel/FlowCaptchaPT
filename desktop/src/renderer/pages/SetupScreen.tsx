import { useState } from 'react'
import { ArrowRight, Database, FolderOpen, HardDrive, Recycle } from 'lucide-react'
import type { AppState } from '../../shared/types'
import { api } from '../api'
import { AppLogo } from '../components/AppLogo'
import { useNotify } from '../components/Toast'
import { Spinner } from '../components/ui'

const NOTES = [
  { icon: Database, text: 'Lưu profile Chrome, database và log của mọi instance.' },
  { icon: HardDrive, text: 'Profile Chrome khá nặng — nên đặt ở ổ còn nhiều chỗ trống.' },
  { icon: Recycle, text: <>Có thể trỏ vào thư mục <code>backend</code> cũ để dùng lại profile và DB đang có.</> },
]

export function SetupScreen({ state }: { state: AppState }) {
  const notify = useNotify()
  const [dir, setDir] = useState(state.defaultDataDir)
  const [saving, setSaving] = useState(false)
  const save = async () => {
    setSaving(true)
    try { notify(await api.saveSettings({ ...state.settings, dataDir: dir })) } finally { setSaving(false) }
  }
  return (
    <div className="flex min-h-screen items-center justify-center p-8">
      <div className="w-full max-w-xl motion-safe:animate-dialog-in">
        <div className="mb-8 flex flex-col items-center text-center">
          <AppLogo size={64} />
          <h1 className="mt-5 text-2xl font-semibold tracking-tight text-slate-50">Chào mừng tới FlowCaptcha Manager</h1>
          <p className="mt-2 text-sm text-slate-400">Bước duy nhất trước khi bắt đầu: chọn thư mục dữ liệu.</p>
        </div>
        <form className="card space-y-5 p-6" onSubmit={e => { e.preventDefault(); void save() }}>
          <label className="block">
            <span className="label">Thư mục dữ liệu</span>
            <div className="flex gap-2">
              <input className="input font-mono" value={dir} onChange={e => setDir(e.target.value)} autoFocus />
              <button type="button" className="btn-ghost" onClick={async () => { const d = await api.chooseDirectory(dir); if (d) setDir(d) }}>
                <FolderOpen className="h-4 w-4" aria-hidden="true" />Chọn…
              </button>
            </div>
          </label>
          <ul className="space-y-2.5">
            {NOTES.map(({ icon: I, text }, i) => (
              <li key={i} className="flex gap-3 text-[13px] text-slate-400">
                <I className="mt-0.5 h-4 w-4 shrink-0 text-slate-500" aria-hidden="true" /><span>{text}</span>
              </li>
            ))}
          </ul>
          <button type="submit" className="btn-primary h-10 w-full" disabled={saving || !dir.trim()}>
            {saving ? <Spinner /> : null}Bắt đầu<ArrowRight className="h-4 w-4" aria-hidden="true" />
          </button>
        </form>
      </div>
    </div>
  )
}
