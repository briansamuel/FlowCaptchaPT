import { useEffect, useRef, useState } from 'react'
import { Eraser, FileText, SquareTerminal, X } from 'lucide-react'
import { api } from '../api'
import { Switch } from './Field'
import { IconButton } from './ui'

const MAX = 2000
const ERR = /\b(ERROR|CRITICAL|FATAL|Traceback|Exception)\b|❌/
const WARN = /\bWARN(ING)?\b|⚠/

function lineClass(l: string): string {
  if (ERR.test(l)) return 'text-rose-300'
  if (WARN.test(l)) return 'text-amber-200'
  return 'text-slate-300'
}

export function LogPanel({ logKey, title, onClose }: { logKey: string; title: string; onClose: () => void }) {
  const [lines, setLines] = useState<string[]>([])
  const [follow, setFollow] = useState(true)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let alive = true
    setLines([])
    api.getLogs(logKey).then(l => { if (alive) setLines(l) })
    const off = api.onLog((k, l) => {
      if (k !== logKey) return
      setLines(prev => {
        const next = prev.concat(l)
        return next.length > MAX ? next.slice(-MAX) : next
      })
    })
    return () => { alive = false; off() }
  }, [logKey])

  useEffect(() => {
    if (follow && ref.current) ref.current.scrollTop = ref.current.scrollHeight
  }, [lines, follow])

  return (
    <section aria-label={`Log ${title}`}
      className="fixed bottom-0 left-60 right-0 z-30 flex h-[42vh] flex-col border-t border-slate-700/80 bg-[#050913] shadow-[0_-12px_32px_rgba(0,0,0,0.45)] motion-safe:animate-fade-in">
      <div className="flex items-center gap-3 border-b border-slate-800 px-4 py-2">
        <SquareTerminal className="h-4 w-4 text-cyan-300" aria-hidden="true" />
        <h2 className="text-sm font-semibold text-slate-100">{title}</h2>
        <span className="chip tabular-nums">{lines.length} dòng</span>
        <div className="ml-auto flex items-center gap-3">
          <Switch label="Tự cuộn" checked={follow} onChange={setFollow} />
          <span className="h-5 w-px bg-slate-800" aria-hidden="true" />
          <IconButton icon={Eraser} label="Xoá màn hình" onClick={async () => { await api.clearLogs(logKey); setLines([]) }} />
          <IconButton icon={FileText} label="Mở file log" onClick={() => void api.openLogFile(logKey)} />
          <IconButton icon={X} label="Đóng log" onClick={onClose} />
        </div>
      </div>
      <div ref={ref} className="flex-1 overflow-auto px-4 py-2 font-mono text-xs leading-5">
        {lines.length
          ? lines.map((l, i) => <div key={i} className={`whitespace-pre-wrap break-all ${lineClass(l)}`}>{l || ' '}</div>)
          : <div className="text-slate-500">Chưa có log.</div>}
      </div>
    </section>
  )
}
