import type { ReactElement } from 'react'

const statuses = [
  ['Empty', '#DBEAFE'],
  ['Occupied', '#10B981'],
  ['Selected', '#2563EB'],
  ['Blocked', '#EF4444'],
  ['Reserved', '#F59E0B'],
] as const

export function StatusLegend(): ReactElement {
  return (
    <div className="flex flex-wrap items-center gap-3 text-xs font-medium text-muted">
      {statuses.map(([label, color]) => (
        <span key={label} className="inline-flex items-center gap-2">
          <span
            className="h-2.5 w-2.5 rounded-sm border border-slate-300"
            style={{ backgroundColor: color }}
          />
          {label}
        </span>
      ))}
    </div>
  )
}

