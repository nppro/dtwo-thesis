import type { ReactElement } from 'react'
import type { LucideIcon } from 'lucide-react'
import { ArrowDownRight, ArrowUpRight, Minus } from 'lucide-react'

export type MetricTrend = 'positive' | 'warning' | 'negative' | 'neutral'

interface MetricCardProps {
  icon: LucideIcon
  label: string
  value: string
  comparison: string
  trend: MetricTrend
}

const trendClasses: Record<MetricTrend, string> = {
  positive: 'bg-success-soft text-success',
  warning: 'bg-warning-soft text-warning',
  negative: 'bg-danger-soft text-danger',
  neutral: 'bg-muted-soft text-muted',
}

const trendIcon = {
  positive: ArrowUpRight,
  warning: ArrowUpRight,
  negative: ArrowDownRight,
  neutral: Minus,
}

export function MetricCard({
  icon: Icon,
  label,
  value,
  comparison,
  trend,
}: MetricCardProps): ReactElement {
  const TrendIcon = trendIcon[trend]

  return (
    <article className="dtwo-card-pad">
      <div className="flex items-start justify-between gap-4">
        <div className="rounded-xl bg-primary-soft p-2.5 text-primary">
          <Icon size={20} />
        </div>
        <span
          className={`inline-flex items-center gap-1 rounded-full px-2 py-1 text-xs font-semibold ${trendClasses[trend]}`}
        >
          <TrendIcon size={13} />
          {comparison}
        </span>
      </div>
      <div className="mt-5">
        <p className="text-sm font-medium text-muted">{label}</p>
        <p className="mt-1 text-2xl font-bold text-foreground">{value}</p>
      </div>
    </article>
  )
}
