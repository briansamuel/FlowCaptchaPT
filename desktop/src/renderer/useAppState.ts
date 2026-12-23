import { useCallback, useEffect, useState } from 'react'
import type { AppState } from '../shared/types'
import { api } from './api'

export function useAppState() {
  const [state, setState] = useState<AppState | null>(null)
  const refresh = useCallback(async () => setState(await api.getState()), [])
  useEffect(() => {
    void refresh()
    const offStatus = api.onStatus(s => setState(prev => (prev ? { ...prev, statuses: { ...prev.statuses, [s.key]: s } } : prev)))
    const offState = api.onStateChanged(() => void refresh())
    return () => { offStatus(); offState() }
  }, [refresh])
  return { state, refresh }
}

export function useNow(ms: number): number {
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), ms)
    return () => clearInterval(t)
  }, [ms])
  return now
}
