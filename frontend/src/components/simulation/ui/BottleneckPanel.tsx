import type { ReactElement } from 'react'
import type { WebSocketStateUpdate } from '../../../types/warehouse'

type Segment = WebSocketStateUpdate['pickers_in_aisles'][number]

interface Props { segments: Segment[] }

export function BottleneckPanel({ segments }: Props): ReactElement {
  const top3 = [...segments]
    .sort((a, b) => b.blocking_probability - a.blocking_probability)
    .slice(0, 3)

  if (!top3.length) return <></>

  return (
    <div className="space-y-2">
      <p className="text-xs font-semibold uppercase tracking-wide text-muted">Bottlenecks</p>
      {top3.map(s => (
        <div key={s.segment_label} className="rounded-lg border border-card-border bg-card px-3 py-2">
          <div className="mb-1 flex justify-between text-xs">
            <span className="font-semibold text-foreground">{s.segment_label}</span>
            <span className={s.blocking_probability > 0.7 ? 'font-bold text-danger' : 'text-warning'}>
              {(s.blocking_probability * 100).toFixed(0)}%
            </span>
          </div>
          <div className="h-1.5 overflow-hidden rounded-full bg-slate-200">
            <div
              className="h-full rounded-full transition-all duration-500"
              style={{
                width: `${s.blocking_probability * 100}%`,
                background: s.blocking_probability > 0.7 ? 'var(--danger)' : 'var(--warning)',
              }}
            />
          </div>
        </div>
      ))}
    </div>
  )
}
