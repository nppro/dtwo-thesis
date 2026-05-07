import type { ReactElement } from 'react'
import { X } from 'lucide-react'
import { SelectedObjectPanel } from './SelectedObjectPanel'
import type { SelectedWarehouseObject } from './types'

interface SelectedObjectDrawerProps {
  open: boolean
  selectedObject: SelectedWarehouseObject
  isLoading: boolean
  onClose: () => void
}

export function SelectedObjectDrawer({
  open,
  selectedObject,
  isLoading,
  onClose,
}: SelectedObjectDrawerProps): ReactElement | null {
  if (!open) return null

  return (
    <aside className="absolute bottom-0 right-0 top-0 z-30 w-[320px] border-l border-card-border bg-card/98 p-4 shadow-card backdrop-blur">
      <div className="mb-4 flex items-center justify-between">
        <h2 className="text-sm font-bold text-foreground">Object Details</h2>
        <button type="button" onClick={onClose} className="dtwo-icon-button h-8 w-8">
          <X size={16} />
        </button>
      </div>
      <SelectedObjectPanel selectedObject={selectedObject} isLoading={isLoading} />
    </aside>
  )
}

