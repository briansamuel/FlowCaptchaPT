import { useState } from 'react'
import { Plus, Trash2 } from 'lucide-react'

type Row = [string, string]

export function KeyValueEditor({ value, onChange, prefix }: { value: Record<string, string>; onChange: (v: Record<string, string>) => void; prefix: 'FC' | 'FM' }) {
  const [rows, setRows] = useState<Row[]>(() => Object.entries(value))
  const commit = (r: Row[]) => {
    setRows(r)
    onChange(Object.fromEntries(r.filter(([k]) => k.trim()).map(([k, v]) => [k.trim(), v])))
  }
  return (
    <div className="space-y-2">
      {rows.length === 0 && <p className="text-[13px] text-slate-500">Chưa có biến nào.</p>}
      {rows.map(([k, v], i) => (
        <div key={i} className="flex items-center gap-2">
          <input className="input font-mono" placeholder={`${prefix}_TEN_BIEN`} value={k} aria-label={`Tên biến ${i + 1}`}
            onChange={e => commit(rows.map((r, j) => (j === i ? [e.target.value.toUpperCase(), r[1]] : r)))} />
          <span className="text-slate-600" aria-hidden="true">=</span>
          <input className="input font-mono" placeholder="giá trị" value={v} aria-label={`Giá trị biến ${i + 1}`}
            onChange={e => commit(rows.map((r, j) => (j === i ? [r[0], e.target.value] : r)))} />
          <button type="button" className="btn-icon hover:text-rose-300" onClick={() => commit(rows.filter((_, j) => j !== i))}
            aria-label={`Xoá biến ${k || i + 1}`} title="Xoá biến"><Trash2 className="h-4 w-4" /></button>
        </div>
      ))}
      <button type="button" className="btn-ghost btn-sm" onClick={() => setRows([...rows, ['', '']])}>
        <Plus className="h-4 w-4" aria-hidden="true" />Thêm biến
      </button>
    </div>
  )
}
