import { useState } from 'react'
import { LogIn, Play, ScrollText, SlidersHorizontal, Square, Variable } from 'lucide-react'
import type { AppState } from '../../shared/types'
import { api } from '../api'
import { Field, Switch } from '../components/Field'
import { KeyValueEditor } from '../components/KeyValueEditor'
import { StatusBadge, isActiveState } from '../components/StatusBadge'
import { useNotify } from '../components/Toast'
import { Alert, IconButton, PageHeader, SaveBar, Section, Spinner } from '../components/ui'
import { useDraft } from '../useDraft'

function parseSlots(profiles: string, defaultHeadless: boolean) {
  return profiles.split(',').map(s => s.trim()).filter(Boolean).map(raw => {
    const [name, mode] = raw.split(':')
    const headless = mode ? mode.toLowerCase() === 'headless' : defaultHeadless
    return { raw, name, headless }
  })
}

export function MintPage({ state, onLogs }: { state: AppState; onLogs: (key: string, title: string) => void }) {
  const notify = useNotify()
  const { draft: f, set, reset, dirty, rev } = useDraft(state.settings.mint)
  const [busy, setBusy] = useState<string | null>(null)
  const st = state.statuses['mint']
  const login = state.statuses['mint-login']
  const active = isActiveState(st)
  const slots = parseSlots(f.profiles, f.headless)

  const act = async (label: string, fn: () => Promise<Parameters<typeof notify>[0]>, ok?: string) => {
    setBusy(label)
    try { notify(await fn(), ok) } finally { setBusy(null) }
  }
  const save = () => act('save', () => api.saveSettings({ ...state.settings, mint: f }), 'Đã lưu — restart mint-service để áp dụng')

  return (
    <div className="space-y-6">
      <PageHeader title="Mint-service"
        description="Một dịch vụ giữ Chrome đã đăng nhập Flow, mint token reCAPTCHA cho mọi instance."
        actions={<>
          <StatusBadge status={st} />
          <IconButton icon={ScrollText} label="Xem log mint-service" onClick={() => onLogs('mint', 'Mint-service')} />
          {active
            ? <button className="btn-danger" disabled={!!busy} onClick={() => act('stop', () => api.stopMint())}>{busy === 'stop' ? <Spinner /> : <Square className="h-4 w-4" aria-hidden="true" />}Stop</button>
            : <button className="btn-success" disabled={!!busy} onClick={() => act('start', () => api.startMint())}>{busy === 'start' ? <Spinner /> : <Play className="h-4 w-4" aria-hidden="true" />}Start</button>}
        </>} />

      <Section title="Cấu hình" icon={SlidersHorizontal} description="Thay đổi có hiệu lực sau khi restart mint-service.">
        <div className="space-y-5">
          <div className="grid grid-cols-3 gap-4">
            <Field label="Port"><input className="input font-mono tabular-nums" type="number" value={f.port} onChange={e => set('port', Number(e.target.value))} /></Field>
            <Field label="CDP port gốc" hint="Slot i dùng port gốc + i − 1."><input className="input font-mono tabular-nums" type="number" value={f.baseCdpPort} onChange={e => set('baseCdpPort', Number(e.target.value))} /></Field>
            <Field label="Xoá dữ liệu mỗi (phút)" hint="0 = tắt."><input className="input font-mono tabular-nums" type="number" min={0} value={f.clearIntervalMin} onChange={e => set('clearIntervalMin', Number(e.target.value))} /></Field>
          </div>
          <Field label="Profiles" hint={<>Biến <code>FM_PROFILES</code>. Cách nhau dấu phẩy; thêm <code>:headed</code> / <code>:headless</code> cho từng profile. Token video chỉ ổn với headed.</>}>
            <input className="input font-mono" value={f.profiles} onChange={e => set('profiles', e.target.value)} />
          </Field>
          <div className="grid grid-cols-2 gap-4">
            <Switch label="Bật cùng Start all" description="Khởi động mint-service khi bấm Start all." checked={f.enabled} onChange={v => set('enabled', v)} />
            <Switch label="Mặc định headless" description="Áp dụng cho profile không ghi rõ :headed / :headless." checked={f.headless} onChange={v => set('headless', v)} />
          </div>
        </div>
      </Section>

      <Section title="Đăng nhập profile" icon={LogIn}
        description="Chỉ làm được khi mint-service đã dừng. Đăng nhập Google Flow, mở một project, rồi đóng cửa sổ."
        actions={<>
          <StatusBadge status={login} showMessage={false} />
          <IconButton icon={ScrollText} label="Xem log đăng nhập" onClick={() => onLogs('mint-login', 'Đăng nhập mint')} />
        </>}>
        {active && <div className="mb-4"><Alert variant="warning">Dừng mint-service trước khi đăng nhập profile.</Alert></div>}
        {slots.length === 0
          ? <p className="text-sm text-slate-500">Chưa khai báo profile nào ở mục Cấu hình.</p>
          : (
            <ul className="divide-y divide-slate-800/70 overflow-hidden rounded-lg border border-slate-800/80">
              {slots.map((s, i) => (
                <li key={s.raw} className="flex items-center gap-4 px-4 py-3">
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-slate-800/80 font-mono text-xs text-slate-300">{i + 1}</span>
                  <div className="mr-auto min-w-0">
                    <div className="truncate font-mono text-sm text-slate-100">{s.name}</div>
                    <div className="text-xs text-slate-500">CDP {f.baseCdpPort + i}</div>
                  </div>
                  <span className={`chip ${s.headless ? '' : 'border-cyan-400/30 text-cyan-200'}`}>{s.headless ? 'headless' : 'headed'}</span>
                  <button className="btn-ghost btn-sm" disabled={active || isActiveState(login) || !!busy}
                    onClick={() => act(`login:${i}`, () => api.mintLogin(i + 1))}>
                    {busy === `login:${i}` ? <Spinner /> : <LogIn className="h-3.5 w-3.5" aria-hidden="true" />}Đăng nhập
                  </button>
                </li>
              ))}
            </ul>
          )}
      </Section>

      <Section title="Biến môi trường thêm" icon={Variable} description={<>Các biến <code>FM_…</code> truyền thêm cho mint-service.</>}>
        <KeyValueEditor key={rev} prefix="FM" value={f.extraEnv} onChange={v => set('extraEnv', v)} />
      </Section>

      <SaveBar dirty={dirty} saving={busy === 'save'} onSave={save} onReset={reset} />
    </div>
  )
}
