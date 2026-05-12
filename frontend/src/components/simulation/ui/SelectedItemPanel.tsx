import type { ReactElement } from 'react'
import { X } from 'lucide-react'
import type { StorageLocationResult } from '../../../types/warehouse'

const LEVEL_NAMES: Record<number, string> = {
  1: 'Low reach (1 m)',
  2: 'Mid shelf (2 m)',
  3: 'High shelf (3 m)',
  4: 'Top shelf (4 m) — vehicle required',
}

interface Props {
  selection: StorageLocationResult | null
  onClose:   () => void
}

export function SelectedItemPanel({ selection, onClose }: Props): ReactElement {
  if (!selection) return <></>

  return (
    <div className="absolute right-0 top-0 z-20 h-full w-72 border-l border-card-border bg-card p-5 shadow-lg">
      <div className="mb-4 flex items-center justify-between">
        <h3 className="font-mono text-lg font-bold text-foreground">{selection.label}</h3>
        <button
          onClick={onClose}
          className="rounded-lg p-1 text-muted hover:bg-slate-100 hover:text-foreground"
        >
          <X size={16} />
        </button>
      </div>
      <dl className="space-y-3 text-sm">
        <div>
          <dt className="text-muted">Zone</dt>
          <dd className="font-semibold text-foreground">{selection.zone}</dd>
        </div>
        <div>
          <dt className="text-muted">Aisle</dt>
          <dd className="font-semibold text-foreground">{selection.aisle}</dd>
        </div>
        <div>
          <dt className="text-muted">Shelf level</dt>
          <dd className={`font-semibold ${selection.z_level >= 3 ? 'text-warning' : 'text-foreground'}`}>
            {LEVEL_NAMES[selection.z_level]}
          </dd>
        </div>
        <div>
          <dt className="text-muted">Position</dt>
          <dd className="font-mono text-foreground">x={selection.x_cm} cm, y={selection.y_cm} cm</dd>
        </div>
        <div>
          <dt className="text-muted">Slot width</dt>
          <dd className="font-mono text-foreground">
            {selection.slot_width_cm} cm{' '}
            {selection.z_level >= 3
              ? '(full-width carton unit)'
              : '(narrow slot)'}
          </dd>
        </div>
      </dl>
    </div>
  )
}
