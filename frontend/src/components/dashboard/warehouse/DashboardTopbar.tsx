import type { ReactElement } from 'react'
import { Pause, Play } from 'lucide-react'
import type {
  SimulationSpeed,
  WarehouseLayoutLevel,
  WarehouseStrategy,
} from './types'

interface DashboardTopbarProps {
  layout: WarehouseLayoutLevel
  strategy: WarehouseStrategy
  dataset: string
  isRunning: boolean
  simulationTime: string
  speed: SimulationSpeed
  onLayoutChange: (layout: WarehouseLayoutLevel) => void
  onStrategyChange: (strategy: WarehouseStrategy) => void
  onDatasetChange: (dataset: string) => void
  onRunningChange: (isRunning: boolean) => void
}

export function DashboardTopbar({
  layout,
  strategy,
  dataset,
  isRunning,
  simulationTime,
  speed,
  onLayoutChange,
  onStrategyChange,
  onDatasetChange,
  onRunningChange,
}: DashboardTopbarProps): ReactElement {
  return (
    <section className="dtwo-card flex flex-wrap items-center justify-between gap-4 px-5 py-4">
      <div>
        <h1 className="text-xl font-bold text-foreground md:text-2xl">
          DTWO Warehouse Digital Twin
        </h1>
        <p className="mt-1 text-sm text-muted">
          Live simulation view · {speed} · {simulationTime}
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <select
          value={layout}
          onChange={(event) => onLayoutChange(event.target.value as WarehouseLayoutLevel)}
          className="dtwo-select"
        >
          <option>Z1.0</option>
          <option>Z2.0</option>
          <option>Z3.0</option>
          <option>Z4.0</option>
        </select>
        <select
          value={strategy}
          onChange={(event) => onStrategyChange(event.target.value as WarehouseStrategy)}
          className="dtwo-select"
        >
          <option>FCFS</option>
          <option>Sequential</option>
          <option>DTWO Joint</option>
        </select>
        <select
          value={dataset}
          onChange={(event) => onDatasetChange(event.target.value)}
          className="dtwo-select"
        >
          <option value="footwear">Footwear warehouse</option>
          <option value="synthetic">Synthetic stress test</option>
          <option value="notebook">Notebook export</option>
        </select>
        <span
          className={[
            'inline-flex h-9 items-center rounded-full border px-3 text-xs font-semibold',
            isRunning
              ? 'border-success/20 bg-success-soft text-success'
              : 'border-warning/25 bg-warning-soft text-warning',
          ].join(' ')}
        >
          {isRunning ? 'Running' : 'Paused'}
        </span>
        <button
          type="button"
          onClick={() => onRunningChange(!isRunning)}
          className="inline-flex h-9 items-center gap-2 rounded-lg bg-primary px-3 text-sm font-semibold text-white shadow-sm"
        >
          {isRunning ? <Pause size={16} /> : <Play size={16} />}
          {isRunning ? 'Pause' : 'Start'}
        </button>
      </div>
    </section>
  )
}

