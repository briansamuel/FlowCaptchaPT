import { createContext, useCallback, useContext, useState, type ReactNode } from 'react'
import { CircleAlert, CircleCheck, X } from 'lucide-react'
import type { Result } from '../../shared/types'

type Notify = (r: Result<unknown>, okMsg?: string) => void
const Ctx = createContext<Notify>(() => {})

interface Item { id: number; ok: boolean; text: string }

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Item[]>([])
  const dismiss = (id: number) => setItems(x => x.filter(i => i.id !== id))
  const notify = useCallback<Notify>((r, okMsg) => {
    const text = r.ok ? okMsg : (r.errors?.length ? r.errors : ['Lỗi không rõ']).join('\n')
    if (!text) return
    const id = Date.now() + Math.random()
    setItems(x => [...x, { id, ok: r.ok, text }])
    setTimeout(() => dismiss(id), r.ok ? 3500 : 9000)
  }, [])
  return (
    <Ctx.Provider value={notify}>
      {children}
      <div className="pointer-events-none fixed bottom-5 right-5 z-50 flex w-[380px] flex-col gap-2" aria-live="polite">
        {items.map(i => (
          <div key={i.id} role={i.ok ? 'status' : 'alert'}
            className="pointer-events-auto flex items-start gap-3 rounded-xl border border-slate-700/80 bg-slate-900/95 px-4 py-3 shadow-2xl shadow-black/40 backdrop-blur motion-safe:animate-toast-in">
            {i.ok
              ? <CircleCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" aria-hidden="true" />
              : <CircleAlert className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" aria-hidden="true" />}
            <div className="min-w-0 flex-1">
              <div className="text-sm font-medium text-slate-100">{i.ok ? 'Thành công' : 'Có lỗi'}</div>
              <div className="mt-0.5 whitespace-pre-line break-words text-[13px] text-slate-400">{i.text}</div>
            </div>
            <button className="btn-icon -mr-1.5 -mt-1 h-7 w-7" onClick={() => dismiss(i.id)} aria-label="Đóng thông báo"><X className="h-3.5 w-3.5" /></button>
          </div>
        ))}
      </div>
    </Ctx.Provider>
  )
}

export const useNotify = (): Notify => useContext(Ctx)
