import type { ReactElement } from 'react'
import type { SocketStatus } from '../../types/warehouseScene'

interface SimulationStatusPanelProps {
  readonly socketStatus: SocketStatus
  readonly totalCells: number
  readonly occupied: number
  readonly empty: number
  readonly waveLoading: boolean
  readonly waveError: string | null
}

export function SimulationStatusPanel({
  socketStatus,
  totalCells,
  occupied,
  empty,
  waveLoading,
  waveError,
}: SimulationStatusPanelProps): ReactElement {
  const realtimeColor = socketStatus === 'open' ? 'text-success' : 'text-danger'

  return (
    <div className="rounded-2xl border border-slate-200 bg-white/95 p-4 shadow-card">
      <div className="mb-3 flex items-center justify-between">
        <p className="text-sm font-bold text-slate-900">Simulation Status</p>
        <span className={`rounded-full bg-slate-100 px-2 py-1 text-[11px] font-bold ${realtimeColor}`}>
          {socketStatus}
        </span>
      </div>
      <div className="grid grid-cols-3 gap-2 text-center">
        <div className="rounded-xl bg-slate-50 p-2">
          <p className="text-[11px] text-slate-500">Cells</p>
          <p className="text-base font-bold text-slate-900">{totalCells.toLocaleString()}</p>
        </div>
        <div className="rounded-xl bg-success-soft p-2">
          <p className="text-[11px] text-success">Occupied</p>
          <p className="text-base font-bold text-success">{occupied.toLocaleString()}</p>
        </div>
        <div className="rounded-xl bg-primary-soft p-2">
          <p className="text-[11px] text-primary">Empty</p>
          <p className="text-base font-bold text-primary">{empty.toLocaleString()}</p>
        </div>
      </div>
      {waveLoading ? <p className="mt-3 text-xs text-slate-500">Refreshing wave status...</p> : null}
      {waveError ? <p className="mt-3 text-xs font-semibold text-danger">{waveError}</p> : null}
    </div>
  )
}
