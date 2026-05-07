import type { ReactElement } from 'react'
import type { WarehouseLayers } from './types'

const layerLabels: Array<[keyof WarehouseLayers, string]> = [
  ['rackFrames', 'Rack frames'],
  ['emptySlots', 'Empty slots'],
  ['occupiedItems', 'Occupied items'],
  ['cellIds', 'Cell IDs'],
  ['showAllLevels', 'Show all levels'],
  ['highlightSelectedLevel', 'Highlight selected level'],
  ['heatmap', 'Congestion heatmap'],
  ['pickerRoutes', 'Picker routes'],
  ['zoneLabels', 'Zone labels'],
  ['navigationGraph', 'Navigation graph'],
  ['skuDensity', 'SKU density'],
]

interface LayerToggleGroupProps {
  layers: WarehouseLayers
  onChange: (layers: WarehouseLayers) => void
}

export function LayerToggleGroup({
  layers,
  onChange,
}: LayerToggleGroupProps): ReactElement {
  return (
    <div className="space-y-2">
      {layerLabels.map(([key, label]) => (
        <label
          key={key}
          className="flex items-center justify-between rounded-xl border border-card-border bg-card px-3 py-2.5 text-sm font-medium text-slate-700"
        >
          <span>{label}</span>
          <input
            type="checkbox"
            checked={layers[key]}
            onChange={(event) => onChange({ ...layers, [key]: event.target.checked })}
            className="h-4 w-4 accent-primary"
          />
        </label>
      ))}
    </div>
  )
}
