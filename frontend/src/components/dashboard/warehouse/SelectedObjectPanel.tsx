import type { ReactElement } from 'react'
import { Box, Loader2, MousePointer2 } from 'lucide-react'
import type { SelectedWarehouseObject } from './types'

function formatNumber(value: number): string {
  return new Intl.NumberFormat('en-US', { maximumFractionDigits: 1 }).format(value)
}

interface SelectedObjectPanelProps {
  selectedObject: SelectedWarehouseObject
  isLoading: boolean
}

export function SelectedObjectPanel({
  selectedObject,
  isLoading,
}: SelectedObjectPanelProps): ReactElement {
  return (
    <section className="dtwo-card-pad">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-base font-semibold text-foreground">Selected Object</h2>
        {isLoading ? <Loader2 size={16} className="animate-spin text-muted" /> : null}
      </div>

      {!selectedObject ? (
        <div className="mt-5 flex items-center gap-2 rounded-xl bg-muted-soft p-4 text-sm text-muted">
          <MousePointer2 size={16} />
          Select a cell or picker in the scene.
        </div>
      ) : null}

      {selectedObject?.type === 'cell' ? (
        <div className="mt-4 space-y-3 text-sm">
          <div className="flex items-center gap-2">
            <Box size={17} className="text-primary" />
            <span className="font-mono text-lg font-bold">{selectedObject.item.id}</span>
          </div>
          {[
            ['Level', `Z${selectedObject.item.zLevel}.0`],
            ['Shelf', selectedObject.item.shelfId ?? 'Unassigned'],
            ['Zone', selectedObject.item.zone ?? 'Unknown'],
            ['Status', selectedObject.item.status],
            ['Item ID', selectedObject.item.itemId ?? 'Empty'],
            ['Occupancy', String(selectedObject.item.occupancy)],
            ['Coordinates', `${formatNumber(selectedObject.item.position.x)}, ${formatNumber(selectedObject.item.position.y)}, ${formatNumber(selectedObject.item.position.z)} cm`],
            ['Dimensions', `${formatNumber(selectedObject.item.dimensions.width)} x ${formatNumber(selectedObject.item.dimensions.depth)} x ${formatNumber(selectedObject.item.dimensions.height)} cm`],
          ].map(([label, value]) => (
            <div key={label} className="flex justify-between gap-4 border-b border-card-border pb-2 last:border-0">
              <span className="text-muted">{label}</span>
              <span className="text-right font-medium capitalize text-slate-700">{value}</span>
            </div>
          ))}
        </div>
      ) : null}

      {selectedObject?.type === 'picker' ? (
        <div className="mt-4 space-y-3 text-sm">
          <p className="font-mono text-lg font-bold">{selectedObject.item.id}</p>
          {[
            ['Status', selectedObject.item.status],
            ['Current route', `${selectedObject.item.route.length} waypoints`],
            ['Delay', `${selectedObject.item.delayMinutes} min`],
            ['Next target', selectedObject.item.nextTarget],
          ].map(([label, value]) => (
            <div key={label} className="flex justify-between gap-4 border-b border-card-border pb-2 last:border-0">
              <span className="text-muted">{label}</span>
              <span className="text-right font-medium capitalize text-slate-700">{value}</span>
            </div>
          ))}
        </div>
      ) : null}
    </section>
  )
}
