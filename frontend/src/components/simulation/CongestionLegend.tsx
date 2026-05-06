import type { ReactElement } from 'react'

const levels = [
  ['Low', 'heatmap-low'],
  ['Medium', 'heatmap-medium'],
  ['High', 'heatmap-high'],
  ['Very High', 'heatmap-very-high'],
] as const

export function CongestionLegend(): ReactElement {
  return (
    <div className="flex flex-wrap items-center gap-3 text-xs font-medium text-muted">
      {levels.map(([label, className]) => (
        <span key={label} className="inline-flex items-center gap-2">
          <span className={`h-2.5 w-2.5 rounded-full ${className}`} />
          {label}
        </span>
      ))}
    </div>
  )
}
