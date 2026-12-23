import type { ProcState, ProcStatus } from '../../shared/types'

const LABEL: Record<ProcState, string> = {
  stopped: 'Đã dừng', starting: 'Đang khởi động', running: 'Đang chạy',
  stopping: 'Đang dừng', crashed: 'Lỗi', external: 'Chạy ngoài app',
}
const PILL: Record<ProcState, string> = {
  stopped: 'bg-slate-500/10 text-slate-300 ring-slate-500/25',
  starting: 'bg-amber-500/10 text-amber-200 ring-amber-500/30',
  running: 'bg-emerald-500/10 text-emerald-300 ring-emerald-500/30',
  stopping: 'bg-amber-500/10 text-amber-200 ring-amber-500/30',
  crashed: 'bg-rose-500/10 text-rose-300 ring-rose-500/30',
  external: 'bg-sky-500/10 text-sky-300 ring-sky-500/30',
}
export const DOT: Record<ProcState, string> = {
  stopped: 'bg-slate-500', starting: 'bg-amber-400 motion-safe:animate-pulse', running: 'bg-emerald-400',
  stopping: 'bg-amber-400 motion-safe:animate-pulse', crashed: 'bg-rose-500', external: 'bg-sky-400',
}

export function StatusBadge({ status, showMessage = true }: { status?: ProcStatus; showMessage?: boolean }) {
  const st = status?.state ?? 'stopped'
  return (
    <span className="inline-flex flex-col items-start gap-1">
      <span className="inline-flex flex-wrap items-center gap-1.5">
        <span className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${PILL[st]}`}>
          <span className={`h-1.5 w-1.5 rounded-full ${DOT[st]}`} aria-hidden="true" />
          {LABEL[st]}
        </span>
        {status?.unhealthy && (
          <span className="whitespace-nowrap rounded-full bg-rose-500/10 px-2 py-0.5 text-xs font-medium text-rose-300 ring-1 ring-inset ring-rose-500/30">
            Không phản hồi
          </span>
        )}
      </span>
      {showMessage && status?.message && <span className="max-w-xs text-xs text-amber-300/90">{status.message}</span>}
    </span>
  )
}

/** Cham trang thai nho (sidebar). */
export function StatusDot({ status, label }: { status?: ProcStatus; label: string }) {
  const st = status?.state ?? 'stopped'
  return <span className={`h-2 w-2 rounded-full ${DOT[st]}`} role="img" aria-label={`${label}: ${LABEL[st]}`} title={LABEL[st]} />
}

export const isActiveState = (s?: ProcStatus): boolean =>
  !!s && (s.state === 'starting' || s.state === 'running' || s.state === 'stopping' || s.state === 'external')
