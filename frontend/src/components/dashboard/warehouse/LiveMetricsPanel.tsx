import type { ReactElement } from 'react'
import { Activity, GitBranch, TimerReset, TrendingUp, Users } from 'lucide-react'

interface Metric {
  label: string
  value: string
  hint: string
  icon: typeof Users
  tone: string
}

const metrics: Metric[] = [
  { label: 'Active pickers', value: '18', hint: '+3 vs baseline', icon: Users, tone: 'text-primary bg-primary-soft' },
  { label: 'Blocked pickers', value: '2', hint: 'Main corridor', icon: Activity, tone: 'text-danger bg-danger-soft' },
  { label: 'Congestion index', value: '0.38', hint: 'Low-medium', icon: GitBranch, tone: 'text-warning bg-warning-soft' },
  { label: 'Throughput', value: '571/h', hint: '+38.6%', icon: TrendingUp, tone: 'text-success bg-success-soft' },
  { label: 'Re-planning latency', value: '184 ms', hint: 'Stable', icon: TimerReset, tone: 'text-violet bg-violet/10' },
]

export function LiveMetricsPanel(): ReactElement {
  return (
    <section className="dtwo-card-pad">
      <h2 className="text-base font-semibold text-foreground">Live Metrics</h2>
      <div className="mt-4 grid gap-3">
        {metrics.map(({ label, value, hint, icon: Icon, tone }) => (
          <div key={label} className="flex items-center gap-3 rounded-xl border border-card-border p-3">
            <div className={`rounded-lg p-2 ${tone}`}>
              <Icon size={17} />
            </div>
            <div className="min-w-0 flex-1">
              <p className="text-xs font-medium text-muted">{label}</p>
              <p className="text-lg font-bold text-foreground">{value}</p>
            </div>
            <span className="text-right text-xs font-medium text-muted">{hint}</span>
          </div>
        ))}
      </div>
    </section>
  )
}

