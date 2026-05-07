import type { ReactElement } from 'react'
import type { SceneLayers } from '../../types/warehouseScene'

interface LayerControlsProps {
  readonly layers: SceneLayers
  readonly onChange: (layers: SceneLayers) => void
}

const layerOptions: readonly { readonly key: keyof SceneLayers; readonly label: string }[] = [
  { key: 'shelfRows', label: 'Shelf rows' },
  { key: 'emptyCells', label: 'Empty slots' },
  { key: 'occupiedItems', label: 'Occupied items' },
  { key: 'corridors', label: 'Corridors' },
  { key: 'aisleSegments', label: 'Aisles' },
  { key: 'pickers', label: 'Pickers' },
  { key: 'congestion', label: 'Congestion' },
  { key: 'labels', label: 'Labels' },
]

export function LayerControls({ layers, onChange }: LayerControlsProps): ReactElement {
  return (
    <div className="space-y-2">
      <p className="text-xs font-bold uppercase tracking-wide text-slate-500">Layers</p>
      <div className="grid grid-cols-2 gap-2">
        {layerOptions.map((option) => (
          <label
            key={option.key}
            className="flex cursor-pointer items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700"
          >
            <input
              type="checkbox"
              checked={layers[option.key]}
              onChange={(event) => onChange({ ...layers, [option.key]: event.target.checked })}
              className="h-3.5 w-3.5 accent-primary"
            />
            {option.label}
          </label>
        ))}
      </div>
    </div>
  )
}
