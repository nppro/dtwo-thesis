import type { ReactElement } from 'react'
import type { WarehouseLevel } from '../../types/warehouseScene'

interface LevelSelectorProps {
  readonly selectedLevel: WarehouseLevel
  readonly showAllLevels: boolean
  readonly onLevelChange: (level: WarehouseLevel) => void
  readonly onShowAllLevelsChange: (value: boolean) => void
}

const levels: readonly WarehouseLevel[] = ['1', '2', '3', '4']

export function LevelSelector({
  selectedLevel,
  showAllLevels,
  onLevelChange,
  onShowAllLevelsChange,
}: LevelSelectorProps): ReactElement {
  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <p className="text-xs font-bold uppercase tracking-wide text-slate-500">Shelf level</p>
        <label className="flex items-center gap-2 text-xs font-semibold text-slate-600">
          <input
            type="checkbox"
            checked={showAllLevels}
            onChange={(event) => onShowAllLevelsChange(event.target.checked)}
            className="h-3.5 w-3.5 accent-primary"
          />
          Show all
        </label>
      </div>
      <div className="grid grid-cols-4 gap-1 rounded-xl bg-slate-100 p-1">
        {levels.map((level) => (
          <button
            key={level}
            type="button"
            onClick={() => onLevelChange(level)}
            className={`rounded-lg px-3 py-1.5 text-xs font-bold transition ${
              selectedLevel === level ? 'bg-white text-primary shadow-sm' : 'text-slate-500 hover:text-slate-800'
            }`}
          >
            Z{level}.0
          </button>
        ))}
      </div>
    </div>
  )
}
