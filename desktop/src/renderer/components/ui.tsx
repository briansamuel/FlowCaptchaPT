import { useEffect, useLayoutEffect, useRef, useState, type ComponentType, type ReactNode } from 'react'
import { Check, CircleAlert, Copy, Ellipsis, Info, LoaderCircle, TriangleAlert, type LucideProps } from 'lucide-react'

export type Icon = ComponentType<LucideProps>

export function Spinner({ className = 'h-4 w-4' }: { className?: string }) {
  return <LoaderCircle className={`motion-safe:animate-spin ${className}`} aria-hidden="true" />
}

export function PageHeader({ title, description, actions }: { title: string; description?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="flex flex-wrap items-end gap-x-6 gap-y-3">
      <div className="mr-auto min-w-0">
        <h1 className="text-2xl font-semibold tracking-tight text-slate-50">{title}</h1>
        {description && <p className="mt-1 text-sm text-slate-400">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  )
}

export function Section({ title, description, icon: I, actions, children, className = '' }: {
  title: string; description?: ReactNode; icon?: Icon; actions?: ReactNode; children: ReactNode; className?: string
}) {
  return (
    <section className={`card ${className}`}>
      <div className={`flex gap-3 border-b border-slate-800/80 px-5 py-4 ${description ? 'items-start' : 'items-center'}`}>
        {I && <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-slate-800/80 text-cyan-300"><I className="h-4 w-4" aria-hidden="true" /></span>}
        <div className="mr-auto min-w-0">
          <h2 className="text-[15px] font-semibold text-slate-100">{title}</h2>
          {description && <p className="mt-0.5 text-[13px] text-slate-400">{description}</p>}
        </div>
        {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
      </div>
      <div className="p-5">{children}</div>
    </section>
  )
}

const ALERT = {
  danger: { box: 'border-rose-500/30 bg-rose-500/10 text-rose-200', icon: CircleAlert, iconCls: 'text-rose-400' },
  warning: { box: 'border-amber-500/30 bg-amber-500/10 text-amber-100', icon: TriangleAlert, iconCls: 'text-amber-400' },
  info: { box: 'border-sky-500/30 bg-sky-500/10 text-sky-100', icon: Info, iconCls: 'text-sky-400' },
} as const

export function Alert({ variant = 'info', title, children }: { variant?: keyof typeof ALERT; title?: string; children: ReactNode }) {
  const a = ALERT[variant]
  return (
    <div role={variant === 'danger' ? 'alert' : 'status'} className={`flex gap-3 rounded-xl border px-4 py-3 text-sm ${a.box}`}>
      <a.icon className={`mt-0.5 h-4 w-4 shrink-0 ${a.iconCls}`} aria-hidden="true" />
      <div className="min-w-0">
        {title && <div className="font-medium">{title}</div>}
        <div className={title ? 'mt-0.5 opacity-90' : ''}>{children}</div>
      </div>
    </div>
  )
}

export function EmptyState({ icon: I, title, description, action }: { icon: Icon; title: string; description?: ReactNode; action?: ReactNode }) {
  return (
    <div className="card flex flex-col items-center px-6 py-14 text-center">
      <span className="flex h-12 w-12 items-center justify-center rounded-xl bg-slate-800/80 text-cyan-300"><I className="h-6 w-6" aria-hidden="true" /></span>
      <h3 className="mt-4 text-base font-semibold text-slate-100">{title}</h3>
      {description && <p className="mt-1 max-w-md text-sm text-slate-400">{description}</p>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  )
}

const TONE = { neutral: 'text-slate-50', good: 'text-emerald-300', bad: 'text-rose-300', info: 'text-cyan-300' } as const

export function Stat({ label, value, icon: I, tone = 'neutral', sub }: { label: string; value: ReactNode; icon: Icon; tone?: keyof typeof TONE; sub?: ReactNode }) {
  return (
    <div className="card flex items-center gap-4 px-5 py-4">
      <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-slate-800/80 text-slate-300"><I className="h-5 w-5" aria-hidden="true" /></span>
      <div className="min-w-0">
        <div className="text-[13px] text-slate-400">{label}</div>
        <div className={`text-2xl font-semibold tabular-nums leading-tight ${TONE[tone]}`}>{value}</div>
        {sub && <div className="text-xs text-slate-500">{sub}</div>}
      </div>
    </div>
  )
}

/** Thanh noi o day trang khi form co thay doi chua luu. */
export function SaveBar({ dirty, saving, onSave, onReset, saveLabel = 'Lưu thay đổi' }: {
  dirty: boolean; saving?: boolean; onSave: () => void; onReset: () => void; saveLabel?: string
}) {
  if (!dirty) return null
  return (
    <div className="sticky bottom-4 z-10 motion-safe:animate-fade-in">
      <div className="flex items-center gap-3 rounded-xl border border-cyan-400/30 bg-slate-900/95 px-4 py-3 shadow-2xl shadow-black/40 backdrop-blur">
        <span className="h-2 w-2 rounded-full bg-cyan-400" aria-hidden="true" />
        <span className="mr-auto text-sm text-slate-200">Có thay đổi chưa lưu</span>
        <button className="btn-ghost btn-sm" onClick={onReset} disabled={saving}>Hoàn tác</button>
        <button className="btn-primary btn-sm" onClick={onSave} disabled={saving}>{saving && <Spinner />}{saveLabel}</button>
      </div>
    </div>
  )
}

export function CodeBlock({ text, className = '' }: { text: string; className?: string }) {
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    await navigator.clipboard.writeText(text)
    setCopied(true)
    setTimeout(() => setCopied(false), 1500)
  }
  return (
    <div className="relative">
      <pre className={`code-block ${className}`}>{text || '(trống)'}</pre>
      <button className="btn-icon absolute right-2 top-2 bg-slate-900/80" onClick={copy} aria-label="Sao chép" title="Sao chép">
        {copied ? <Check className="h-4 w-4 text-emerald-400" /> : <Copy className="h-4 w-4" />}
      </button>
    </div>
  )
}

export function IconButton({ icon: I, label, onClick, disabled, busy, tone = '' }: {
  icon: Icon; label: string; onClick: () => void; disabled?: boolean; busy?: boolean; tone?: string
}) {
  return (
    <button className={`btn-icon ${tone}`} onClick={onClick} disabled={disabled || busy} aria-label={label} title={label}>
      {busy ? <Spinner /> : <I className="h-4 w-4" aria-hidden="true" />}
    </button>
  )
}

export interface MenuItem { label: string; icon: Icon; onSelect: () => void; disabled?: boolean; danger?: boolean; hint?: string }

/** Menu "..." — dat position:fixed de khong bi khung bang (overflow-x-auto) cat mat. */
export function Menu({ label, items }: { label: string; items: (MenuItem | 'divider')[] }) {
  const [open, setOpen] = useState(false)
  const [pos, setPos] = useState<{ top: number; right: number } | null>(null)
  const btn = useRef<HTMLButtonElement>(null)
  const list = useRef<HTMLDivElement>(null)

  useLayoutEffect(() => {
    if (!open || !btn.current) return
    const r = btn.current.getBoundingClientRect()
    const h = items.length * 36 + 12
    const top = r.bottom + 4 + h > window.innerHeight ? Math.max(8, r.top - 4 - h) : r.bottom + 4
    setPos({ top, right: window.innerWidth - r.right })
  }, [open, items.length])

  useEffect(() => {
    if (!open) return
    const focusables = () => Array.from(list.current?.querySelectorAll<HTMLButtonElement>('[role=menuitem]:not(:disabled)') ?? [])
    focusables()[0]?.focus()
    const close = () => setOpen(false)
    const onDown = (e: MouseEvent) => {
      if (!list.current?.contains(e.target as Node) && !btn.current?.contains(e.target as Node)) close()
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { close(); btn.current?.focus(); return }
      if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return
      e.preventDefault()
      const f = focusables()
      const i = f.indexOf(document.activeElement as HTMLButtonElement)
      f[(i + (e.key === 'ArrowDown' ? 1 : -1) + f.length) % f.length]?.focus()
    }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    window.addEventListener('resize', close)
    window.addEventListener('scroll', close, true)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
      window.removeEventListener('resize', close)
      window.removeEventListener('scroll', close, true)
    }
  }, [open])

  return (
    <>
      <button ref={btn} className={`btn-icon ${open ? 'bg-slate-800 text-slate-100' : ''}`} onClick={() => setOpen(o => !o)}
        aria-label={label} title={label} aria-haspopup="menu" aria-expanded={open}>
        <Ellipsis className="h-4 w-4" aria-hidden="true" />
      </button>
      {open && pos && (
        <div ref={list} role="menu" aria-label={label} style={{ top: pos.top, right: pos.right }}
          className="fixed z-50 w-60 rounded-xl border border-slate-700/80 bg-slate-900 p-1.5 shadow-2xl shadow-black/50 motion-safe:animate-menu-in">
          {items.map((it, i) => it === 'divider'
            ? <div key={`d${i}`} role="separator" className="my-1 h-px bg-slate-800" />
            : (
              <button key={it.label} role="menuitem" disabled={it.disabled} title={it.hint}
                onClick={() => { setOpen(false); it.onSelect() }}
                className={`flex h-9 w-full cursor-pointer items-center gap-2.5 rounded-md px-2.5 text-left text-sm outline-none transition-colors focus-visible:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40 ${it.danger ? 'text-rose-300 hover:bg-rose-500/10 focus-visible:bg-rose-500/10' : 'text-slate-200 hover:bg-slate-800'}`}>
                <it.icon className="h-4 w-4 shrink-0 opacity-80" aria-hidden="true" />
                {it.label}
              </button>
            ))}
        </div>
      )}
    </>
  )
}
