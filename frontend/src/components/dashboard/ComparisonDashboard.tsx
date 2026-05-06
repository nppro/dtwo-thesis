import type { ReactElement } from 'react'
import { SimulationPanel } from '../simulation/SimulationPanel'
import { ResultTable } from '../ui/ResultTable'
import { StrategyBadge } from '../ui/StrategyBadge'

const rows = [
  { metric: 'Fulfillment time', fcfs: '184.2 min', sequential: '151.8 min', dtwo: '119.6 min' },
  { metric: 'Congestion index', fcfs: '0.71', sequential: '0.54', dtwo: '0.38' },
  { metric: 'Throughput', fcfs: '412/h', sequential: '486/h', dtwo: '571/h' },
  { metric: 'Re-planning latency', fcfs: 'n/a', sequential: '96 ms', dtwo: '184 ms' },
]

const columns = [
  { key: 'metric', label: 'Metric' },
  { key: 'fcfs', label: 'FCFS', align: 'right' },
  { key: 'sequential', label: 'Sequential', align: 'right' },
  { key: 'dtwo', label: 'DTWO Joint', align: 'right' },
] as const

export default function ComparisonDashboard(): ReactElement {
  return (
    <div className="mx-auto flex max-w-[1600px] flex-col gap-6">
      <div>
        <h1 className="dtwo-page-title">Strategy Comparison</h1>
        <p className="mt-2 max-w-3xl text-sm leading-6 text-muted">
          Split operational view comparing baseline FCFS behavior against joint
          DTWO optimization and the sequential intermediate strategy.
        </p>
      </div>

      <div className="grid gap-6 xl:grid-cols-2">
        <div className="space-y-3">
          <StrategyBadge strategy="FCFS" />
          <SimulationPanel title="FCFS Baseline Heatmap" accent="red" />
        </div>
        <div className="space-y-3">
          <StrategyBadge strategy="DTWO Joint" />
          <SimulationPanel title="DTWO Joint Optimized Heatmap" accent="green" />
        </div>
      </div>

      <section className="dtwo-card-pad">
        <h2 className="dtwo-section-title mb-4">Comparative Results</h2>
        <ResultTable columns={columns} rows={rows} />
      </section>
    </div>
  )
}
