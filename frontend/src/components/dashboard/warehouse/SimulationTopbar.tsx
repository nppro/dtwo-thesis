import type { ReactElement } from 'react'
import { Pause, Play } from 'lucide-react'
import type {
  SimulationSpeed,
  WarehouseLayoutLevel,
  WarehouseStrategy,
} from './types'

interface SimulationTopbarProps {
  layout: WarehouseLayoutLevel
  strategy: WarehouseStrategy
  dataset: string
  speed: SimulationSpeed
  isRunning: boolean
  simulationTime: string
  onLayoutChange: (layout: WarehouseLayoutLevel) => void
  onStrategyChange: (strategy: WarehouseStrategy) => void
  onDatasetChange: (dataset: string) => void
  onSpeedChange: (speed: SimulationSpeed) => void
  onRunningChange: (isRunning: boolean) => void
}

export function SimulationTopbar({
  layout,
  strategy,
  dataset,
  speed,
  isRunning,
  simulationTime,
  onLayoutChange,
  onStrategyChange,
  onDatasetChange,
  onSpeedChange,
  onRunningChange,
}: SimulationTopbarProps): ReactElement {
  return (
    <header className="flex h-16 shrink-0 items-center justify-between gap-4 border-b border-card-border bg-card px-4">
      <div>
        <h1 className="text-base font-bold text-foreground md:text-lg">DTWO Simulation</h1>
        <p className="hidden text-xs text-muted md:block">Warehouse Digital Twin control room</p>
      </div>

      <div className="flex min-w-0 flex-wrap items-center justify-end gap-2">
        <select value={dataset} onChange={(event) => onDatasetChange(event.target.value)} className="dtwo-select">
          <option value="footwear">Footwear warehouse</option>
          <option value="synthetic">Synthetic stress test</option>
          <option value="notebook">Notebook export</option>
        </select>
        <select value={layout} onChange={(event) => onLayoutChange(event.target.value as WarehouseLayoutLevel)} className="dtwo-select">
          <option>Z1.0</option>
          <option>Z2.0</option>
          <option>Z3.0</option>
          <option>Z4.0</option>
        </select>
        <select value={strategy} onChange={(event) => onStrategyChange(event.target.value as WarehouseStrategy)} className="dtwo-select">
          <option>FCFS</option>
          <option>Sequential</option>
          <option>DTWO Joint</option>
        </select>
        <select value={speed} onChange={(event) => onSpeedChange(event.target.value as SimulationSpeed)} className="dtwo-select">
          <option>1x</option>
          <option>2x</option>
          <option>5x</option>
        </select>
        <span className={['inline-flex h-9 items-center rounded-full border px-3 text-xs font-semibold', isRunning ? 'border-success/20 bg-success-soft text-success' : 'border-warning/25 bg-warning-soft text-warning'].join(' ')}>
          {isRunning ? 'Running' : 'Paused'}
        </span>
        <span className="hidden h-9 items-center rounded-full border border-card-border bg-muted-soft px-3 font-mono text-xs font-semibold text-slate-700 sm:inline-flex">
          {simulationTime}
        </span>
        <button
          type="button"
          onClick={() => onRunningChange(!isRunning)}
          className="inline-flex h-9 items-center gap-2 rounded-lg bg-primary px-3 text-sm font-semibold text-white"
        >
          {isRunning ? <Pause size={16} /> : <Play size={16} />}
          {isRunning ? 'Pause' : 'Start'}
        </button>
      </div>
    </header>
  )
}

