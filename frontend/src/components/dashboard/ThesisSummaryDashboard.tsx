import type { ReactElement } from 'react'
import { BarChart3, CheckCircle2 } from 'lucide-react'

const cards = [
  ['RQ1', 'Strategy Performance', 'DTWO Joint outperforms operational baselines.'],
  ['RQ2', 'Congestion Predictor', 'Short-horizon risk can be estimated from live state.'],
  ['RQ3', 'Layout Sensitivity', 'Layout geometry changes congestion variance.'],
  ['RQ4', 'Wave Release', 'Release timing interacts with routing quality.'],
  ['RQ5', 'Sim-to-Real Validity', 'Calibration assumptions should be reported explicitly.'],
  ['RQ6', 'Scalability & Latency', 'Thesis-scale latency remains dashboard-compatible.'],
  ['RQ7', 'Transfer Learning', 'Constraint-enhanced models improve transfer robustness.'],
] as const

export default function ThesisSummaryDashboard({
  title = 'Thesis Summary',
}: {
  title?: string
}): ReactElement {
  return (
    <div className="mx-auto max-w-[1400px]">
      <div className="mb-6">
        <h1 className="dtwo-page-title">{title}</h1>
        <p className="mt-2 max-w-3xl text-sm leading-6 text-muted">
          Summary cards for the DTWO research questions and exported notebook outputs.
        </p>
      </div>

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {cards.map(([rq, heading, finding]) => (
          <article key={rq} className="dtwo-card-pad">
            <div className="flex items-center justify-between">
              <span className="rounded-full bg-primary-soft px-2.5 py-1 text-xs font-semibold text-primary">
                {rq}
              </span>
              <CheckCircle2 size={18} className="text-success" />
            </div>
            <div className="mt-5 rounded-xl border border-card-border bg-muted-soft p-4">
              <BarChart3 className="text-primary" size={28} />
              <div className="mt-4 h-16 rounded-lg bg-card" />
            </div>
            <h2 className="mt-5 text-base font-semibold text-foreground">{heading}</h2>
            <p className="mt-2 text-sm leading-6 text-muted">{finding}</p>
          </article>
        ))}
      </div>
    </div>
  )
}
