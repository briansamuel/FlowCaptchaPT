import { Fragment, useState } from 'react'
import {
  Activity, AppWindow, CircleAlert, ExternalLink, Globe, LogIn, Pencil, Play, Plus, RotateCw, ScrollText, Server, Square, Trash2,
} from 'lucide-react'
import type { AppState, Instance, Result } from '../../shared/types'
import { instKey } from '../../shared/types'
import { describeProxy, proxyEnabled } from '../../shared/proxy'
import { api } from '../api'
import { fmtUptime } from '../format'
import { useNow } from '../useAppState'
import { InstanceForm } from '../components/InstanceForm'
import { Modal } from '../components/Modal'
import { StatusBadge, isActiveState } from '../components/StatusBadge'
import { useNotify } from '../components/Toast'
import { Alert, CodeBlock, EmptyState, IconButton, Menu, PageHeader, Spinner, Stat } from '../components/ui'

const TH = 'px-3 py-2.5 xl:px-4 text-left text-xs font-medium uppercase tracking-wider text-slate-500'

export function InstancesPage({ state, onLogs }: { state: AppState; onLogs: (key: string, title: string) => void }) {
  const notify = useNotify()
  const now = useNow(1000)
  const [editing, setEditing] = useState<{ inst: Instance; originalId: string | null } | null>(null)
  const [ready, setReady] = useState<{ name: string; body: unknown } | null>(null)
  const [removing, setRemoving] = useState<Instance | null>(null)
  const [busy, setBusy] = useState<string | null>(null)

  const run = async (label: string, p: () => Promise<Result<unknown>>, okMsg?: string) => {
    setBusy(label)
    try { notify(await p(), okMsg) } finally { setBusy(null) }
  }

  const checkReady = async (inst: Instance) => {
    setBusy(`ready:${inst.id}`)
    try {
      const r = await api.checkReady(inst.id)
      if (r.value !== undefined) setReady({ name: inst.name, body: r.value })
      else notify(r)
    } finally { setBusy(null) }
  }

  const remove = async () => {
    if (!removing) return
    const inst = removing
    setRemoving(null)
    notify(await api.deleteInstance(inst.id), `Đã xoá cấu hình “${inst.name}”`)
  }

  const statuses = state.instances.map(i => state.statuses[instKey(i.id)])
  const running = statuses.filter(isActiveState).length
  const crashed = statuses.filter(s => s?.state === 'crashed' || s?.unhealthy).length
  const chrome = statuses.filter(s => s?.chromeOpen).length
  const addNew = async () => setEditing({ inst: await api.suggestInstance(), originalId: null })

  return (
    <div className="space-y-6">
      <PageHeader title="Instances" description="Các FlowCore đang được quản lý: khởi động, theo dõi và xem log."
        actions={<>
          <button className="btn-ghost" disabled={!!busy} onClick={() => run('all:stop', () => api.stopAll(), 'Đã dừng tất cả')}>
            {busy === 'all:stop' ? <Spinner /> : <Square className="h-4 w-4" aria-hidden="true" />}Stop all
          </button>
          <button className="btn-success" disabled={!!busy} onClick={() => run('all:start', () => api.startAll(), 'Đã gửi lệnh Start all')}>
            {busy === 'all:start' ? <Spinner /> : <Play className="h-4 w-4" aria-hidden="true" />}Start all
          </button>
          <button className="btn-primary" onClick={addNew}><Plus className="h-4 w-4" aria-hidden="true" />Thêm instance</button>
        </>} />

      {!state.detected.backendFound && (
        <Alert variant="danger" title="Không tìm thấy backend">Đường dẫn đang dò: <code>{state.detected.backend}</code></Alert>
      )}

      {state.instances.length > 0 && (
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          <Stat label="Tổng instance" value={state.instances.length} icon={Server} />
          <Stat label="Đang chạy" value={running} icon={Activity} tone={running ? 'good' : 'neutral'} />
          <Stat label="Lỗi / không phản hồi" value={crashed} icon={CircleAlert} tone={crashed ? 'bad' : 'neutral'} />
          <Stat label="Chrome đang mở" value={chrome} icon={Globe} tone={chrome ? 'info' : 'neutral'} />
        </div>
      )}

      {state.instances.length === 0 ? (
        <EmptyState icon={Server} title="Chưa có instance nào"
          description="Mỗi instance là một FlowCore với port, profile Chrome và database riêng. Tạo instance đầu tiên để bắt đầu."
          action={<button className="btn-primary" onClick={addNew}><Plus className="h-4 w-4" aria-hidden="true" />Thêm instance</button>} />
      ) : (
        <div className="card overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="border-b border-slate-800">
              <tr>
                <th className={TH}>Instance</th><th className={TH}>Trạng thái</th><th className={TH}>Port</th>
                <th className={`${TH} hidden xl:table-cell`}>Hostname</th><th className={`${TH} hidden xl:table-cell`}>Uptime</th>
                <th className={`${TH} text-right`}><span className="sr-only">Thao tác</span></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {state.instances.map(inst => {
                const key = instKey(inst.id)
                const st = state.statuses[key]
                const active = isActiveState(st)
                const b = busy?.endsWith(`:${inst.id}`) ?? false
                return (
                  <Fragment key={inst.id}>
                    <tr className="align-middle transition-colors hover:bg-slate-800/25">
                      <td className="px-3 py-3 xl:px-4">
                        <div className="whitespace-nowrap font-medium text-slate-100">{inst.name}</div>
                        <div className="mt-1 flex items-center gap-1.5 whitespace-nowrap font-mono text-xs text-slate-500">
                          <span>#{inst.id}</span><span aria-hidden="true">·</span><span title="Thư mục profile Chrome">{inst.profileDir}</span>
                          {inst.useMint && <span className="chip py-0 font-sans text-[11px]">mint</span>}
                          {proxyEnabled(inst.proxy) && <span className="chip py-0 font-sans text-[11px]" title={`Proxy: ${describeProxy(inst.proxy)}`}>proxy</span>}
                        </div>
                        {inst.hostname && <div className="mt-0.5 truncate font-mono text-xs text-slate-400 xl:hidden">{inst.hostname}</div>}
                      </td>
                      <td className="px-3 py-3 xl:px-4">
                        <div className="flex flex-col items-start gap-1">
                          <StatusBadge status={st} />
                          {(st?.pid || st?.chromeOpen) && (
                            <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5 whitespace-nowrap text-xs">
                              {st?.startedAt && active && <span className="font-mono tabular-nums text-slate-300 xl:hidden" title="Uptime">{fmtUptime(now - st.startedAt)}</span>}
                              {st?.pid && <span className="font-mono text-slate-500">PID {st.pid}</span>}
                              {st?.chromeOpen && <span className="inline-flex items-center gap-1 text-sky-300"><Globe className="h-3 w-3" aria-hidden="true" />Chrome</span>}
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="whitespace-nowrap px-3 py-3 font-mono tabular-nums xl:px-4">
                        <div className="text-slate-200">{inst.port}</div>
                        <div className="text-xs text-slate-500">CDP {inst.cdpPort}</div>
                      </td>
                      <td className="hidden px-4 py-3 text-xs xl:table-cell">{inst.hostname ? <span className="font-mono text-slate-300">{inst.hostname}</span> : <span className="text-slate-600">—</span>}</td>
                      <td className="hidden whitespace-nowrap px-4 py-3 font-mono text-xs tabular-nums text-slate-300 xl:table-cell">
                        {st?.startedAt && active ? fmtUptime(now - st.startedAt) : <span className="text-slate-600">—</span>}
                      </td>
                      <td className="px-3 py-3 xl:px-4">
                        <div className="flex items-center justify-end gap-1">
                          {active
                            ? <button className="btn-ghost btn-sm hover:border-rose-500/50 hover:text-rose-200" aria-label="Stop" title="Stop" disabled={b} onClick={() => run(`stop:${inst.id}`, () => api.stopInstance(inst.id))}>
                                {busy === `stop:${inst.id}` ? <Spinner /> : <Square className="h-3.5 w-3.5" aria-hidden="true" />}<span className="hidden xl:inline">Stop</span>
                              </button>
                            : <button className="btn-ghost btn-sm hover:border-emerald-500/50 hover:text-emerald-200" aria-label="Start" title="Start" disabled={b} onClick={() => run(`start:${inst.id}`, () => api.startInstance(inst.id))}>
                                {busy === `start:${inst.id}` ? <Spinner /> : <Play className="h-3.5 w-3.5" aria-hidden="true" />}<span className="hidden xl:inline">Start</span>
                              </button>}
                          <IconButton icon={RotateCw} label="Restart" busy={busy === `restart:${inst.id}`} disabled={b} onClick={() => run(`restart:${inst.id}`, () => api.restartInstance(inst.id))} />
                          <IconButton icon={ScrollText} label="Xem log" onClick={() => onLogs(key, inst.name)} />
                          <Menu label={`Thêm thao tác cho ${inst.name}`} items={[
                            { label: busy === `ready:${inst.id}` ? 'Đang kiểm tra…' : 'Kiểm tra ready', icon: Activity, disabled: b || !active, onSelect: () => void checkReady(inst) },
                            { label: 'Mở /ui', icon: ExternalLink, disabled: !active, onSelect: () => void run(`ui:${inst.id}`, () => api.openUi(inst.id)) },
                            'divider',
                            { label: 'Mở Chrome', icon: AppWindow, onSelect: () => void run(`chrome:${inst.id}`, () => api.openChrome(inst.id, false)) },
                            { label: 'Đăng nhập Google Flow', icon: LogIn, hint: 'Đăng nhập Google rồi vào một project bất kỳ',
                              onSelect: () => void run(`login:${inst.id}`, () => api.openChrome(inst.id, true), 'Đăng nhập Flow rồi vào một project bất kỳ, sau đó đóng cửa sổ') },
                            'divider',
                            { label: 'Sửa cấu hình', icon: Pencil, onSelect: () => setEditing({ inst, originalId: inst.id }) },
                            { label: 'Xoá', icon: Trash2, danger: true, disabled: active, hint: active ? 'Dừng instance trước khi xoá' : undefined, onSelect: () => setRemoving(inst) },
                          ]} />
                        </div>
                      </td>
                    </tr>
                    {st?.state === 'crashed' && st.lastLines?.length ? (
                      <tr className="bg-rose-500/5">
                        <td colSpan={6} className="px-3 pb-4 pt-0 xl:px-4">
                          <div className="rounded-lg border border-rose-500/25 bg-slate-950/70">
                            <div className="flex items-center gap-2 border-b border-rose-500/20 px-3 py-2 text-xs font-medium text-rose-300">
                              <CircleAlert className="h-3.5 w-3.5" aria-hidden="true" />Dòng log cuối trước khi lỗi
                              <button className="ml-auto cursor-pointer text-rose-200 underline-offset-2 hover:underline" onClick={() => onLogs(key, inst.name)}>Xem toàn bộ log</button>
                            </div>
                            <pre className="max-h-40 overflow-auto whitespace-pre-wrap px-3 py-2 font-mono text-xs text-rose-200/90">{st.lastLines.join('\n')}</pre>
                          </div>
                        </td>
                      </tr>
                    ) : null}
                  </Fragment>
                )
              })}
            </tbody>
          </table>
        </div>
      )}

      {editing && <InstanceForm initial={editing.inst} originalId={editing.originalId} onClose={() => setEditing(null)} />}
      {ready && (
        <Modal title="Kiểm tra ready" description={ready.name} onClose={() => setReady(null)} wide>
          <CodeBlock text={JSON.stringify(ready.body, null, 2)} className="max-h-[60vh]" />
        </Modal>
      )}
      {removing && (
        <Modal title={`Xoá instance “${removing.name}”?`} onClose={() => setRemoving(null)}
          footer={<>
            <button className="btn-ghost" onClick={() => setRemoving(null)}>Huỷ</button>
            <button className="btn-danger" onClick={remove}><Trash2 className="h-4 w-4" aria-hidden="true" />Xoá cấu hình</button>
          </>}>
          <p className="text-sm text-slate-300">Chỉ xoá cấu hình instance khỏi app. Profile Chrome và database trên ổ đĩa <b className="text-slate-100">không bị xoá</b>.</p>
        </Modal>
      )}
    </div>
  )
}
