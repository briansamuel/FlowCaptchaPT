import { useEffect, useId, useRef, type ReactNode } from 'react'
import { X } from 'lucide-react'

export function Modal({ title, description, onClose, children, footer, wide }: {
  title: string; description?: ReactNode; onClose: () => void; children: ReactNode; footer?: ReactNode; wide?: boolean
}) {
  const panel = useRef<HTMLDivElement>(null)
  const titleId = useId()
  // Trang cha render lai moi giay (uptime) -> onClose doi moi lan; giu trong ref de
  // effect chi chay mot lan, khong giat focus khi dang go.
  const closeRef = useRef(onClose)
  closeRef.current = onClose

  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null
    const first = panel.current?.querySelector<HTMLElement>('input, select, textarea, button:not([data-close])')
    ;(first ?? panel.current)?.focus()
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') closeRef.current() }
    document.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('keydown', onKey); prev?.focus() }
  }, [])

  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-slate-950/70 p-8 backdrop-blur-sm motion-safe:animate-fade-in"
      onMouseDown={onClose}>
      <div ref={panel} role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1}
        className={`flex max-h-full w-full flex-col ${wide ? 'max-w-4xl' : 'max-w-2xl'} rounded-2xl border border-slate-700/70 bg-slate-900 shadow-2xl shadow-black/50 outline-none motion-safe:animate-dialog-in`}
        onMouseDown={e => e.stopPropagation()}>
        <div className="flex shrink-0 items-start gap-4 border-b border-slate-800 px-6 py-4">
          <div className="mr-auto min-w-0">
            <h2 id={titleId} className="text-lg font-semibold text-slate-50">{title}</h2>
            {description && <p className="mt-0.5 text-sm text-slate-400">{description}</p>}
          </div>
          <button data-close className="btn-icon -mr-2" onClick={onClose} aria-label="Đóng" title="Đóng (Esc)"><X className="h-4 w-4" /></button>
        </div>
        <div className="min-h-0 flex-1 overflow-auto px-6 py-5">{children}</div>
        {footer && <div className="flex shrink-0 justify-end gap-2 rounded-b-2xl border-t border-slate-800 bg-slate-950/40 px-6 py-4">{footer}</div>}
      </div>
    </div>
  )
}
