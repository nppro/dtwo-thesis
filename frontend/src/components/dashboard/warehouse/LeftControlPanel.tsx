import type { ReactElement } from 'react'
import { Search, SlidersHorizontal } from 'lucide-react'
import type {
  PickerAgentState,
  SimulationSpeed,
  WarehouseLayers,
  WarehouseLayoutLevel,
  WarehouseStrategy,
} from './types'
import { LayerToggleGroup } from './LayerToggleGroup'
import type { WarehouseCell } from '../../../types/warehouse'

interface LeftControlPanelProps {
  layout: WarehouseLayoutLevel
  strategy: WarehouseStrategy
  speed: SimulationSpeed
  searchTerm: string
  layers: WarehouseLayers
  matchingCells: readonly WarehouseCell[]
  matchingPickers: readonly PickerAgentState[]
  selectedCellId: string | null
  onLayoutChange: (layout: WarehouseLayoutLevel) => void
  onStrategyChange: (strategy: WarehouseStrategy) => void
  onSpeedChange: (speed: SimulationSpeed) => void
  onSearchTermChange: (term: string) => void
  onLayersChange: (layers: WarehouseLayers) => void
  onCellSelect: (cellId: string) => void
  onPickerSelect: (picker: PickerAgentState) => void
}

export function LeftControlPanel({
  layout,
  strategy,
  speed,
  searchTerm,
  layers,
  matchingCells,
  matchingPickers,
  selectedCellId,
  onLayoutChange,
  onStrategyChange,
  onSpeedChange,
  onSearchTermChange,
  onLayersChange,
  onCellSelect,
  onPickerSelect,
}: LeftControlPanelProps): ReactElement {
  return (
    <aside className="space-y-4">
      <section className="dtwo-card-pad">
        <div className="mb-4 flex items-center gap-2">
          <SlidersHorizontal size={18} className="text-primary" />
          <h2 className="text-base font-semibold text-foreground">Simulation Controls</h2>
        </div>
        <div className="grid gap-3">
          <label className="grid gap-1.5 text-sm font-medium text-slate-700">
            Layout
            <select
              value={layout}
              onChange={(event) => onLayoutChange(event.target.value as WarehouseLayoutLevel)}
              className="dtwo-select w-full"
            >
              <option>Z1.0</option>
              <option>Z2.0</option>
              <option>Z3.0</option>
              <option>Z4.0</option>
            </select>
          </label>
          <label className="grid gap-1.5 text-sm font-medium text-slate-700">
            Strategy
            <select
              value={strategy}
              onChange={(event) => onStrategyChange(event.target.value as WarehouseStrategy)}
              className="dtwo-select w-full"
            >
              <option>FCFS</option>
              <option>Sequential</option>
              <option>DTWO Joint</option>
            </select>
          </label>
          <div>
            <p className="text-sm font-medium text-slate-700">Simulation speed</p>
            <div className="mt-2 grid grid-cols-3 gap-2">
              {(['1x', '2x', '5x'] as const).map((nextSpeed) => (
                <button
                  key={nextSpeed}
                  type="button"
                  onClick={() => onSpeedChange(nextSpeed)}
                  className={[
                    'rounded-lg border px-3 py-2 text-sm font-semibold',
                    speed === nextSpeed
                      ? 'border-primary bg-primary-soft text-primary'
                      : 'border-card-border bg-card text-slate-600',
                  ].join(' ')}
                >
                  {nextSpeed}
                </button>
              ))}
            </div>
          </div>
        </div>
      </section>

      <section className="dtwo-card-pad">
        <h2 className="mb-4 text-base font-semibold text-foreground">Layers</h2>
        <LayerToggleGroup layers={layers} onChange={onLayersChange} />
      </section>

      <section className="dtwo-card-pad">
        <label htmlFor="warehouse-search" className="text-sm font-semibold text-foreground">
          Search cell or picker
        </label>
        <div className="mt-3 flex items-center gap-2 rounded-xl border border-card-border bg-card px-3 py-2">
          <Search size={16} className="text-muted" />
          <input
            id="warehouse-search"
            value={searchTerm}
            onChange={(event) => onSearchTermChange(event.target.value)}
            placeholder="z1-42 or P-03"
            className="min-w-0 flex-1 bg-transparent text-sm outline-none placeholder:text-muted"
          />
        </div>
        <div className="mt-4 max-h-56 space-y-1 overflow-auto pr-1">
          {matchingPickers.map((picker) => (
            <button
              key={picker.id}
              type="button"
              onClick={() => onPickerSelect(picker)}
              className="flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-sm text-slate-600 hover:bg-muted-soft"
            >
              <span className="font-mono">{picker.id}</span>
              <span className="text-xs capitalize">{picker.status}</span>
            </button>
          ))}
          {matchingCells.map((cell) => (
            <button
              key={cell.id}
              type="button"
              onClick={() => onCellSelect(cell.id)}
              className={[
                'flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-sm transition',
                selectedCellId === cell.id
                  ? 'bg-primary-soft font-semibold text-primary'
                  : 'text-slate-600 hover:bg-muted-soft',
              ].join(' ')}
            >
              <span className="font-mono">{cell.id}</span>
              <span className="text-xs capitalize">{cell.status}</span>
            </button>
          ))}
        </div>
      </section>
    </aside>
  )
}
