import type { ReactElement } from 'react'
import { AlertTriangle } from 'lucide-react'

const alerts = [
  ['High congestion in main corridor', 'Zone D load above threshold for 4 min'],
  ['Picker blocked', 'P-04 waiting near staging crossover'],
  ['Queue increasing', 'Packing buffer approaching 78% capacity'],
] as const

export function AlertsPanel(): ReactElement {
  return (
    <section className="dtwo-card-pad">
      <div className="flex items-center gap-2">
        <AlertTriangle size={17} className="text-warning" />
        <h2 className="text-base font-semibold text-foreground">Active Alerts</h2>
      </div>
      <div className="mt-4 space-y-3">
        {alerts.map(([title, detail], index) => (
          <div
            key={title}
            className={[
              'rounded-xl border p-3',
              index === 0 ? 'border-danger/20 bg-danger-soft' : 'border-warning/20 bg-warning-soft',
            ].join(' ')}
          >
            <p className={index === 0 ? 'text-sm font-semibold text-danger' : 'text-sm font-semibold text-warning'}>
              {title}
            </p>
            <p className="mt-1 text-xs text-slate-600">{detail}</p>
          </div>
        ))}
      </div>
    </section>
  )
}

