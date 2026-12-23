import { useState, type ReactNode } from 'react'
import { KeyRound, Network, Server, Settings } from 'lucide-react'
import { instKey } from '../shared/types'
import { AppLogo } from './components/AppLogo'
import { LogPanel } from './components/LogPanel'
import { StatusDot, isActiveState } from './components/StatusBadge'
import { Spinner, type Icon } from './components/ui'
import { InstancesPage } from './pages/InstancesPage'
import { MintPage } from './pages/MintPage'
import { SettingsPage } from './pages/SettingsPage'
import { SetupScreen } from './pages/SetupScreen'
import { TunnelPage } from './pages/TunnelPage'
import { useAppState } from './useAppState'

type Page = 'instances' | 'mint' | 'tunnel' | 'settings'
const NAV: [Page, string, Icon][] = [
  ['instances', 'Instances', Server], ['mint', 'Mint-service', KeyRound], ['tunnel', 'Tunnel', Network], ['settings', 'Settings', Settings],
]

export default function App() {
  const { state } = useAppState()
  const [page, setPage] = useState<Page>('instances')
  const [log, setLog] = useState<{ key: string; title: string } | null>(null)
  const onLogs = (key: string, title: string) => setLog({ key, title })

  if (!state) {
    return <div className="flex h-screen items-center justify-center gap-3 text-sm text-slate-400"><Spinner className="h-5 w-5 text-cyan-300" />Đang tải…</div>
  }
  if (state.needsSetup) return <SetupScreen state={state} />

  const running = state.instances.filter(i => isActiveState(state.statuses[instKey(i.id)])).length
  const trailing: Record<Page, ReactNode> = {
    instances: <span className="chip tabular-nums" aria-label={`${running} trên ${state.instances.length} instance đang chạy`}>{running}/{state.instances.length}</span>,
    mint: <StatusDot status={state.statuses['mint']} label="Mint-service" />,
    tunnel: <StatusDot status={state.statuses['tunnel']} label="Tunnel" />,
    settings: null,
  }

  return (
    <div className="flex h-screen">
      <nav aria-label="Điều hướng chính" className="flex w-60 shrink-0 flex-col border-r border-slate-800/80 bg-slate-900/70">
        <div className="flex items-center gap-3 px-5 pb-6 pt-5">
          <AppLogo size={36} />
          <div className="min-w-0 leading-tight">
            <div className="text-[15px] font-semibold text-slate-50">FlowCaptcha</div>
            <div className="text-xs text-slate-400">Manager</div>
          </div>
        </div>
        <div className="flex flex-col gap-0.5 px-3">
          {NAV.map(([p, label, I]) => {
            const active = page === p
            return (
              <button key={p} onClick={() => setPage(p)} aria-current={active ? 'page' : undefined}
                className={`focus-ring group flex h-10 cursor-pointer items-center gap-3 rounded-lg px-3 text-left text-sm font-medium transition-colors duration-150 ${active ? 'bg-slate-800 text-slate-50' : 'text-slate-400 hover:bg-slate-800/50 hover:text-slate-200'}`}>
                <I className={`h-[18px] w-[18px] shrink-0 ${active ? 'text-cyan-300' : 'text-slate-500 group-hover:text-slate-300'}`} aria-hidden="true" />
                <span className="mr-auto">{label}</span>
                {trailing[p]}
              </button>
            )
          })}
        </div>
        <div className="mt-auto space-y-2 border-t border-slate-800/80 px-5 py-4 text-xs">
          <div className="flex items-center gap-2 text-slate-400">
            <span className={`h-1.5 w-1.5 rounded-full ${state.detected.backendFound ? 'bg-emerald-400' : 'bg-rose-500'}`} aria-hidden="true" />
            {state.detected.backendFound ? 'Backend sẵn sàng' : 'Không tìm thấy backend'}
          </div>
          <div className="tabular-nums text-slate-500">Phiên bản {state.version}</div>
        </div>
      </nav>
      <main className={`min-w-0 flex-1 overflow-auto ${log ? 'pb-[44vh]' : ''}`}>
        <div className="mx-auto max-w-[1360px] px-8 py-7">
          {page === 'instances' && <InstancesPage state={state} onLogs={onLogs} />}
          {page === 'mint' && <MintPage state={state} onLogs={onLogs} />}
          {page === 'tunnel' && <TunnelPage state={state} onLogs={onLogs} />}
          {page === 'settings' && <SettingsPage state={state} />}
        </div>
      </main>
      {log && <LogPanel logKey={log.key} title={log.title} onClose={() => setLog(null)} />}
    </div>
  )
}
