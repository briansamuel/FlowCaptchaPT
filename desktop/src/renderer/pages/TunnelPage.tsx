import { useState } from 'react'
import { ArrowRight, CheckCircle2, FileCode2, FolderOpen, Network, Play, ScrollText, SlidersHorizontal, Square, Wand2 } from 'lucide-react'
import type { AppState, RouteResult, TunnelSettings } from '../../shared/types'
import { instKey } from '../../shared/types'
import { api } from '../api'
import { Field, Segmented, Switch } from '../components/Field'
import { StatusBadge, isActiveState } from '../components/StatusBadge'
import { useNotify } from '../components/Toast'
import { Alert, CodeBlock, IconButton, PageHeader, SaveBar, Section, Spinner } from '../components/ui'
import { useDraft } from '../useDraft'

export function TunnelPage({ state, onLogs }: { state: AppState; onLogs: (key: string, title: string) => void }) {
  const notify = useNotify()
  const { draft: f, set, reset, dirty } = useDraft(state.settings.tunnel)
  const [preview, setPreview] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const st = state.statuses['tunnel']
  const active = isActiveState(st)
  const routes = state.instances.filter(i => i.hostname)
  const det = state.detected
  const [tunnelName, setTunnelName] = useState(det.defaultTunnelName)
  const [dnsResults, setDnsResults] = useState<RouteResult[] | null>(null)
  const [loginNote, setLoginNote] = useState<string | null>(null)

  const login = async () => {
    setBusy('login')
    try {
      const r = await api.tunnelLogin()
      if (r.ok) setLoginNote(r.value ?? null)
      notify(r, 'Đã đăng nhập Cloudflare')
    } finally { setBusy(null) }
  }
  const create = async () => {
    if (dirty && !confirm('Cấu hình tunnel đang sửa chưa lưu sẽ bị thay bằng tunnel mới. Tiếp tục?')) return
    setBusy('create')
    try {
      const r = await api.tunnelCreate(tunnelName)
      notify(r, r.value ? `Đã tạo tunnel ${r.value.tunnelId}` : undefined)
      if (r.ok) reset()
    } finally { setBusy(null) }
  }
  const routeDns = async () => {
    setBusy('dns')
    try {
      const r = await api.tunnelRouteDns()
      if (r.ok) setDnsResults(r.value ?? [])
      else notify(r)
    } finally { setBusy(null) }
  }

  const act = async (label: string, fn: () => Promise<Parameters<typeof notify>[0]>, ok?: string) => {
    setBusy(label)
    try { notify(await fn(), ok) } finally { setBusy(null) }
  }
  const save = () => act('save', () => api.saveSettings({ ...state.settings, tunnel: f }), 'Đã lưu cấu hình tunnel')
  const showYaml = async () => {
    setBusy('yaml')
    try {
      if (dirty) notify(await api.saveSettings({ ...state.settings, tunnel: f }), 'Đã lưu cấu hình tunnel')
      const r = await api.previewTunnel()
      if (r.ok) setPreview(r.value ?? '')
      else notify(r)
    } finally { setBusy(null) }
  }

  return (
    <div className="space-y-6">
      <PageHeader title="Cloudflare Tunnel" description="Public các instance có hostname ra Internet qua cloudflared."
        actions={<>
          <StatusBadge status={st} />
          <IconButton icon={ScrollText} label="Xem log tunnel" onClick={() => onLogs('tunnel', 'Cloudflare Tunnel')} />
          {active
            ? <button className="btn-danger" disabled={!!busy} onClick={() => act('stop', () => api.stopTunnel())}>{busy === 'stop' ? <Spinner /> : <Square className="h-4 w-4" aria-hidden="true" />}Stop</button>
            : <button className="btn-success" disabled={!!busy} onClick={() => act('start', () => api.startTunnel())}>{busy === 'start' ? <Spinner /> : <Play className="h-4 w-4" aria-hidden="true" />}Start</button>}
        </>} />

      {!det.cloudflaredPath && (
        <Alert variant="warning" title="Không tìm thấy cloudflared.exe">Cài cloudflared hoặc đặt đường dẫn trong Settings.</Alert>
      )}

      <Section title="Thiết lập nhanh" icon={Wand2}
        description={det.cloudflaredPath
          ? <>cloudflared: <code>{det.cloudflaredPath}</code>{det.cloudflaredBundled ? ' (bản đóng gói kèm app)' : ''}. Mỗi máy nên có tunnel riêng — dùng chung tunnel với ingress khác nhau sẽ gây 502.</>
          : 'Cần cloudflared để thiết lập.'}>
        <ol className="space-y-5">
          <li className="flex flex-wrap items-center gap-3">
            <span className="w-6 text-sm font-semibold text-slate-400">1.</span>
            <span className="mr-auto text-sm text-slate-200">Đăng nhập Cloudflare (mở trình duyệt, chọn domain)</span>
            {det.cloudflaredLoggedIn
              ? <span className="inline-flex items-center gap-1.5 text-sm text-emerald-300"><CheckCircle2 className="h-4 w-4" aria-hidden="true" />Đã đăng nhập</span>
              : <button className="btn-ghost btn-sm" disabled={!!busy || !det.cloudflaredPath} onClick={login}>{busy === 'login' && <Spinner />}{busy === 'login' ? 'Đang chờ đăng nhập trong trình duyệt…' : 'Đăng nhập'}</button>}
          </li>
          {loginNote && <p className="pl-9 text-xs text-slate-500">{loginNote}</p>}
          <li className="flex flex-wrap items-center gap-3">
            <span className="w-6 text-sm font-semibold text-slate-400">2.</span>
            <span className="text-sm text-slate-200">Tạo tunnel</span>
            <input className="input ml-auto max-w-xs font-mono" value={tunnelName} aria-label="Tên tunnel" spellCheck={false}
              onChange={e => setTunnelName(e.target.value.trim())} />
            <button className="btn-ghost btn-sm" disabled={!!busy || !det.cloudflaredLoggedIn || active} onClick={create}
              title={active ? 'Dừng tunnel trước' : undefined}>{busy === 'create' && <Spinner />}Tạo & điền cấu hình</button>
          </li>
          <li className="flex flex-wrap items-center gap-3">
            <span className="w-6 text-sm font-semibold text-slate-400">3.</span>
            <span className="mr-auto text-sm text-slate-200">Tạo DNS cho {routes.length} hostname (không ghi đè bản ghi đã có)</span>
            <button className="btn-ghost btn-sm" disabled={!!busy || !det.cloudflaredLoggedIn || !state.settings.tunnel.tunnelId || routes.length === 0} onClick={routeDns}>
              {busy === 'dns' && <Spinner />}Tạo DNS
            </button>
          </li>
          {dnsResults && (
            <ul className="ml-9 divide-y divide-slate-800/70 overflow-hidden rounded-lg border border-slate-800/80">
              {dnsResults.map(d => (
                <li key={d.hostname} className="flex items-start gap-3 px-4 py-2 text-sm">
                  <span className="w-56 shrink-0 truncate font-mono text-slate-100">{d.hostname}</span>
                  <span className={d.status === 'added' || d.status === 'already' ? 'text-emerald-300' : d.status === 'conflict' ? 'text-amber-300' : 'text-rose-300'}>{d.message}</span>
                </li>
              ))}
            </ul>
          )}
          <li className="flex items-center gap-3 text-sm text-slate-400">
            <span className="w-6 font-semibold">4.</span>
            <span>Bấm <b className="text-slate-200">Start</b> ở góc trên để chạy tunnel.</span>
          </li>
        </ol>
      </Section>

      <Section title="Cấu hình" icon={SlidersHorizontal}>
        <div className="space-y-5">
          <Field label="Tunnel ID"><input className="input font-mono" value={f.tunnelId} placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx" onChange={e => set('tunnelId', e.target.value.trim())} /></Field>
          <Field label="File credentials (.json)">
            <div className="flex gap-2">
              <input className="input font-mono" value={f.credentialsFile} onChange={e => set('credentialsFile', e.target.value)} />
              <button className="btn-ghost" onClick={async () => { const p = await api.chooseFile(f.credentialsFile); if (p) set('credentialsFile', p) }}>
                <FolderOpen className="h-4 w-4" aria-hidden="true" />Chọn…
              </button>
            </div>
          </Field>
          <div className="flex flex-wrap items-start gap-x-10 gap-y-5">
            <div>
              <span className="label">Protocol</span>
              <Segmented label="Protocol" value={f.protocol} onChange={v => set('protocol', v)}
                options={[{ value: 'http2', label: 'http2' }, { value: 'quic', label: 'quic' }] as { value: TunnelSettings['protocol']; label: string }[]} />
            </div>
            <div className="pt-7">
              <Switch label="Bật cùng Start all" checked={f.enabled} onChange={v => set('enabled', v)} />
            </div>
          </div>
        </div>
      </Section>

      <Section title="Ingress" icon={Network} description="Sinh tự động từ các instance có hostname. Sửa hostname ở trang Instances.">
        {routes.length === 0
          ? <p className="text-sm text-slate-500">Chưa instance nào có hostname.</p>
          : (
            <ul className="divide-y divide-slate-800/70 overflow-hidden rounded-lg border border-slate-800/80">
              {routes.map(i => (
                <li key={i.id} className="flex items-center gap-3 px-4 py-2.5 text-sm">
                  <span className="min-w-0 truncate font-mono text-slate-100">{i.hostname}</span>
                  <ArrowRight className="h-3.5 w-3.5 shrink-0 text-slate-600" aria-hidden="true" />
                  <span className="mr-auto font-mono text-slate-400">localhost:{i.port}</span>
                  <span className="text-xs text-slate-500">{i.name}</span>
                  <StatusBadge status={state.statuses[instKey(i.id)]} showMessage={false} />
                </li>
              ))}
            </ul>
          )}
      </Section>

      <Section title="File cấu hình cloudflared" icon={FileCode2} description="YAML app sẽ dùng khi chạy tunnel."
        actions={<button className="btn-ghost btn-sm" onClick={showYaml} disabled={!!busy}>{busy === 'yaml' && <Spinner />}{dirty ? 'Lưu & xem trước' : preview === null ? 'Xem trước' : 'Làm mới'}</button>}>
        {preview === null
          ? <p className="text-sm text-slate-500">Bấm “Xem trước” để sinh YAML từ cấu hình hiện tại.</p>
          : <CodeBlock text={preview} className="max-h-96" />}
      </Section>

      <SaveBar dirty={dirty} saving={busy === 'save'} onSave={save} onReset={reset} />
    </div>
  )
}
