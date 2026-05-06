import type { ReactElement } from 'react'
import { Activity, Clock, Menu } from 'lucide-react'
import { StrategyBadge } from '../ui/StrategyBadge'

interface TopbarProps {
  isRunning: boolean
  tick: number
}

export default function Topbar({ isRunning, tick }: TopbarProps): ReactElement {
  return (
    <header className="sticky top-0 z-20 flex min-h-16 items-center justify-between gap-4 border-b border-card-border bg-card/95 px-4 backdrop-blur md:px-6">
      <div className="flex items-center gap-3">
        <button type="button" className="dtwo-icon-button lg:hidden">
          <Menu size={18} />
        </button>
        <div>
          <p className="text-sm font-semibold text-foreground">
            Digital Twin Warehouse Optimization
          </p>
          <p className="hidden text-xs text-muted md:block">
            Thesis demo environment
          </p>
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-end gap-2">
        <select className="dtwo-select" defaultValue="synthetic-warehouse-q4">
          <option value="synthetic-warehouse-q4">Synthetic Q4</option>
          <option value="kaggle-order-lines">Kaggle order lines</option>
          <option value="notebook-export">Notebook export</option>
        </select>
        <select className="dtwo-select" defaultValue="Z2.0">
          <option>Z1.0</option>
          <option>Z2.0</option>
          <option>Z3.0</option>
          <option>Z4.0</option>
        </select>
        <select className="dtwo-select" defaultValue="DTWO Joint">
          <option>FCFS</option>
          <option>Sequential</option>
          <option>DTWO Joint</option>
        </select>
        <StrategyBadge strategy="DTWO Joint" />
        <span
          className={[
            'inline-flex h-9 items-center gap-2 rounded-full border px-3 text-xs font-semibold',
            isRunning
              ? 'border-success/20 bg-success-soft text-success'
              : 'border-warning/25 bg-warning-soft text-warning',
          ].join(' ')}
        >
          <Activity size={14} />
          {isRunning ? 'Running' : 'Paused'}
        </span>
        <span className="hidden h-9 items-center gap-2 rounded-full border border-card-border bg-muted-soft px-3 text-xs font-medium text-muted sm:inline-flex">
          <Clock size={14} />
          Tick {tick.toLocaleString('en-US')}
        </span>
      </div>
    </header>
  )
}
