import type { ReactElement } from 'react'

export type Strategy =
  | 'FCFS'
  | 'Sequential'
  | 'DTWO Joint'
  | 'ML Predictive'
  | 'Constraint Enhanced'

const strategyClasses: Record<Strategy, string> = {
  FCFS: 'border-danger/20 bg-danger-soft text-danger',
  Sequential: 'border-warning/25 bg-warning-soft text-warning',
  'DTWO Joint': 'border-success/20 bg-success-soft text-success',
  'ML Predictive': 'border-primary/20 bg-primary-soft text-primary',
  'Constraint Enhanced': 'border-violet/20 bg-violet/10 text-violet',
}

interface StrategyBadgeProps {
  strategy: Strategy
}

export function StrategyBadge({
  strategy,
}: StrategyBadgeProps): ReactElement {
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-1 text-xs font-semibold ${strategyClasses[strategy]}`}
    >
      {strategy}
    </span>
  )
}
