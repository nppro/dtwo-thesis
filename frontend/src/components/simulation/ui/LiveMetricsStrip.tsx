import type { ReactElement } from 'react'
import { useRunMetrics } from '../../../hooks/useRunMetrics'
import type { RunMetrics } from '../../../types/warehouse'

const METRIC_META: Array<{
  key: keyof RunMetrics
  label: string
  unit: string
}> = [
  { key: 'fulfillment_time_s',       label: 'Fulfillment',  unit: 's'   },
  { key: 'congestion_index',          label: 'Congestion',   unit: ''    },
  { key: 'labor_utilization',         label: 'Utilisation',  unit: '%'   },
  { key: 'throughput_lines_per_hour', label: 'Throughput',   unit: '/hr' },
  { key: 'wave_balance_score',        label: 'Wave Bal.',    unit: ''    },
]

interface Props { runUuid: string }

export function LiveMetricsStrip({ runUuid }: Props): ReactElement {
  const { data } = useRunMetrics(runUuid)

  if (!data) {
    return <div className="h-24 w-full animate-pulse rounded-xl bg-card border border-card-border" />
  }

  return (
    <div className="space-y-2">
      <p className="text-xs font-semibold uppercase tracking-wide text-muted">Live Metrics</p>
      {METRIC_META.map(m => (
        <div
          key={m.key}
          className="flex items-center justify-between rounded-lg border border-card-border bg-card px-3 py-2 text-xs"
        >
          <span className="text-muted">{m.label}</span>
          <span className="font-mono font-semibold text-foreground">
            {typeof data[m.key] === 'number'
              ? m.unit === '%'
                ? `${((data[m.key] as number) * 100).toFixed(1)}%`
                : `${(data[m.key] as number).toFixed(1)}${m.unit}`
              : '—'}
          </span>
        </div>
      ))}
    </div>
  )
}
