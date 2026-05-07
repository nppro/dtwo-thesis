import type { ReactElement } from 'react'
import { CongestionLegend } from '../../simulation/CongestionLegend'
import { StatusLegend } from './StatusLegend'

export function BottomSimulationTimeline(): ReactElement {
  return (
    <div className="absolute bottom-4 left-1/2 z-20 w-[min(900px,calc(100%-2rem))] -translate-x-1/2 rounded-2xl border border-card-border bg-card/95 p-4 shadow-card backdrop-blur">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="grid gap-2">
          <CongestionLegend />
          <StatusLegend />
        </div>
        <div className="flex min-w-[260px] flex-1 items-center gap-2">
          {[1, 2, 3, 4, 5, 6].map((wave) => (
            <div key={wave} className="flex flex-1 flex-col items-center gap-1">
              <div className={['h-2 w-full rounded-full', wave <= 3 ? 'bg-primary' : 'bg-primary-soft'].join(' ')} />
              <span className="text-[10px] font-semibold text-muted">W{wave}</span>
            </div>
          ))}
        </div>
        <div className="hidden h-10 items-end gap-1 sm:flex">
          {[70, 52, 34].map((height, index) => (
            <div key={height} className={['w-6 rounded-t', index === 0 ? 'bg-danger' : index === 1 ? 'bg-warning' : 'bg-success'].join(' ')} style={{ height: `${height}%` }} />
          ))}
        </div>
      </div>
    </div>
  )
}
