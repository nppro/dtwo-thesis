import { useState, type ReactElement } from 'react'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { LeftControlPanel } from './LeftControlPanel'
import type {
  PickerAgentState,
  SimulationSpeed,
  WarehouseLayers,
  WarehouseLayoutLevel,
  WarehouseStrategy,
} from './types'
import type { WarehouseCell } from '../../../types/warehouse'

interface FloatingSimulationControlsProps {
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

export function FloatingSimulationControls(props: FloatingSimulationControlsProps): ReactElement {
  const [collapsed, setCollapsed] = useState(false)

  return (
    <div className="absolute left-4 top-4 z-20">
      {collapsed ? (
        <button
          type="button"
          onClick={() => setCollapsed(false)}
          className="flex h-11 w-11 items-center justify-center rounded-2xl border border-card-border bg-card text-primary shadow-card"
          aria-label="Open simulation controls"
        >
          <ChevronRight size={18} />
        </button>
      ) : (
        <div className="w-[260px] rounded-2xl border border-card-border bg-card/95 p-3 shadow-card backdrop-blur">
          <div className="mb-2 flex items-center justify-between">
            <p className="text-xs font-semibold uppercase tracking-wide text-muted">Controls</p>
            <button type="button" onClick={() => setCollapsed(true)} className="dtwo-icon-button h-8 w-8">
              <ChevronLeft size={16} />
            </button>
          </div>
          <LeftControlPanel {...props} />
        </div>
      )}
    </div>
  )
}

