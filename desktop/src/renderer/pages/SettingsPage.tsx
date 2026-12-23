import { useState } from 'react'
import { FolderOpen, HardDrive, Info, Power, Wrench } from 'lucide-react'
import type { AppState } from '../../shared/types'
import { api } from '../api'
import { Field, Switch } from '../components/Field'
import { useNotify } from '../components/Toast'
import { PageHeader, SaveBar, Section } from '../components/ui'
import { useDraft } from '../useDraft'

function Detected({ path }: { path: string }) {
  return path
    ? <>Đang dùng: <code>{path}</code></>
    : <span className="text-amber-300/90">Không tìm thấy — chọn đường dẫn thủ công.</span>
}

function PathInput({ value, placeholder, onChange, onPick }: { value: string; placeholder?: string; onChange: (v: string) => void; onPick: () => void }) {
  return (
    <div className="flex gap-2">
      <input className="input font-mono" value={value} placeholder={placeholder} onChange={e => onChange(e.target.value)} />
      <button className="btn-ghost" onClick={onPick}><FolderOpen className="h-4 w-4" aria-hidden="true" />Chọn…</button>
    </div>
  )
}

export function SettingsPage({ state }: { state: AppState }) {
  const notify = useNotify()
  const { draft: f, set, reset, dirty } = useDraft(state.settings)
  const [saving, setSaving] = useState(false)
  const pick = (k: 'browserPath' | 'cloudflaredPath') => async () => { const p = await api.chooseFile(f[k]); if (p) set(k, p) }
  const save = async () => {
    setSaving(true)
    try { notify(await api.saveSettings(f), 'Đã lưu cài đặt') } finally { setSaving(false) }
  }

  return (
    <div className="space-y-6">
      <PageHeader title="Settings" description="Thư mục dữ liệu, công cụ ngoài và hành vi khi khởi động." />

      <Section title="Dữ liệu" icon={HardDrive}>
        <Field label="Thư mục dữ liệu" hint="Chứa profile Chrome, database và log. Chỉ đổi được khi mọi process đã dừng.">
          <PathInput value={f.dataDir} onChange={v => set('dataDir', v)}
            onPick={async () => { const d = await api.chooseDirectory(f.dataDir); if (d) set('dataDir', d) }} />
        </Field>
      </Section>

      <Section title="Công cụ" icon={Wrench} description="Để trống để app tự dò.">
        <div className="space-y-5">
          <Field label="Trình duyệt (Chrome / Edge)" hint={<Detected path={state.detected.browserPath} />}>
            <PathInput value={f.browserPath} placeholder="Tự dò" onChange={v => set('browserPath', v)} onPick={pick('browserPath')} />
          </Field>
          <Field label="cloudflared.exe" hint={<Detected path={state.detected.cloudflaredPath} />}>
            <PathInput value={f.cloudflaredPath} placeholder="Tự dò" onChange={v => set('cloudflaredPath', v)} onPick={pick('cloudflaredPath')} />
          </Field>
        </div>
      </Section>

      <Section title="Khởi động" icon={Power}>
        <Switch label="Tự Start all khi mở app" description="Khởi động mọi instance, mint-service và tunnel đã bật." checked={f.startAllOnLaunch} onChange={v => set('startAllOnLaunch', v)} />
      </Section>

      <Section title="Thông tin" icon={Info}>
        <dl className="grid grid-cols-[160px_1fr] gap-x-4 gap-y-3 text-sm">
          <dt className="text-slate-400">Phiên bản app</dt>
          <dd className="font-mono tabular-nums text-slate-200">{state.version}</dd>
          <dt className="text-slate-400">Backend</dt>
          <dd className="flex min-w-0 flex-wrap items-center gap-2">
            <code className="break-all">{state.detected.backend}</code>
            {state.detected.backendFound
              ? <span className="rounded-full bg-emerald-500/10 px-2 py-0.5 text-xs font-medium text-emerald-300 ring-1 ring-inset ring-emerald-500/30">Tìm thấy</span>
              : <span className="rounded-full bg-rose-500/10 px-2 py-0.5 text-xs font-medium text-rose-300 ring-1 ring-inset ring-rose-500/30">Không tìm thấy</span>}
          </dd>
        </dl>
      </Section>

      <SaveBar dirty={dirty} saving={saving} onSave={save} onReset={reset} />
    </div>
  )
}
