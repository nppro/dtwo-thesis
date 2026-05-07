import type { ReactElement } from 'react'

interface FloatingMetricsPanelProps {
  onOpenDetails: () => void
}

const metrics = [
  ['Active Pickers', '18', 'text-primary'],
  ['Blocked', '2', 'text-danger'],
  ['Congestion', '0.38', 'text-warning'],
  ['Latency', '184 ms', 'text-violet'],
] as const

export function FloatingMetricsPanel({ onOpenDetails }: FloatingMetricsPanelProps): ReactElement {
  return (
    <div className="absolute right-4 top-4 z-20 w-[280px] rounded-2xl border border-card-border bg-card/95 p-3 shadow-card backdrop-blur">
      <div className="grid grid-cols-2 gap-2">
        {metrics.map(([label, value, color]) => (
          <div key={label} className="rounded-xl border border-card-border bg-card p-3">
            <p className="text-[11px] font-semibold uppercase tracking-wide text-muted">{label}</p>
            <p className={`mt-1 text-lg font-bold ${color}`}>{value}</p>
          </div>
        ))}
      </div>
      <button
        type="button"
        onClick={onOpenDetails}
        className="mt-3 w-full rounded-lg bg-primary px-3 py-2 text-sm font-semibold text-white"
      >
        Details
      </button>
    </div>
  )
}

