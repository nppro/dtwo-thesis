import type { ReactElement } from 'react'
import type { AppView } from '../../types/navigation'
import { FindingCard } from '../research/FindingCard'
import { ResearchFigureCard } from '../research/ResearchFigureCard'
import { RQNavigation } from '../research/RQNavigation'
import { ResearchTabs } from '../research/ResearchTabs'
import { ResultTable } from '../ui/ResultTable'
import { StrategyBadge } from '../ui/StrategyBadge'

const rqContent: Record<
  string,
  {
    title: string
    question: string
    figureName: string
    findings: readonly string[]
  }
> = {
  RQ1: {
    title: 'Strategy Performance',
    question: 'How does joint optimization compare against FCFS and sequential baselines?',
    figureName: 'fig_rq1_strategy_performance.pdf',
    findings: [
      'DTWO Joint improves fulfillment time while reducing congestion hot spots.',
      'Sequential optimization captures partial gains but misses route-release interactions.',
      'FCFS remains useful as an interpretable operational baseline.',
    ],
  },
  RQ2: {
    title: 'Congestion Predictor',
    question: 'Can short-horizon congestion be predicted from order and route state?',
    figureName: 'fig_rq2_congestion_predictor.pdf',
    findings: [
      'Predictive features should combine aisle load, picker density, and wave composition.',
      'False positives are less costly than missed high-congestion periods.',
    ],
  },
  RQ3: {
    title: 'Layout Sensitivity',
    question: 'How sensitive are results to Z1.0-Z4.0 warehouse layouts?',
    figureName: 'fig_rq3_layout_sensitivity.pdf',
    findings: [
      'Layout changes affect congestion variance more strongly than average throughput.',
      'High-density SKU clusters amplify strategy differences.',
    ],
  },
  RQ4: {
    title: 'Wave Release',
    question: 'How does wave release timing interact with route optimization?',
    figureName: 'fig_rq4_wave_release.pdf',
    findings: [
      'Controlled wave release reduces peak congestion during high-order intervals.',
      'Overly conservative release policies underuse picker capacity.',
    ],
  },
  RQ5: {
    title: 'Sim-to-Real Validity',
    question: 'Which simulation assumptions most affect external validity?',
    figureName: 'fig_rq5_sim_to_real_validity.pdf',
    findings: [
      'Travel-time calibration and picker blocking assumptions dominate validity risk.',
      'Scenario stress tests should accompany aggregate result reporting.',
    ],
  },
  RQ6: {
    title: 'Scalability & Latency',
    question: 'Can the optimization loop meet interactive demo latency constraints?',
    figureName: 'fig_rq6_scalability_latency.pdf',
    findings: [
      'Latency remains below the dashboard threshold for thesis-scale scenarios.',
      'Batching and incremental recomputation are the main future scaling levers.',
    ],
  },
  RQ7: {
    title: 'Transfer Learning',
    question: 'Can learned predictors transfer across layouts and demand profiles?',
    figureName: 'fig_rq7_transfer_learning.pdf',
    findings: [
      'Constraint-enhanced transfer reduces degradation under new layouts.',
      'Layout embeddings should be retained for cross-warehouse generalization.',
    ],
  },
}

const defaultRows = [
  { metric: 'Fulfillment time', baseline: '184.2', dtwo: '119.6', delta: '-35.1%' },
  { metric: 'Congestion index', baseline: '0.71', dtwo: '0.38', delta: '-46.5%' },
  { metric: 'Throughput', baseline: '412', dtwo: '571', delta: '+38.6%' },
]

const defaultColumns = [
  { key: 'metric', label: 'Metric' },
  { key: 'baseline', label: 'Baseline', align: 'right' },
  { key: 'dtwo', label: 'DTWO Joint', align: 'right' },
  { key: 'delta', label: 'Delta', align: 'right' },
] as const

function viewToRq(view: AppView): string {
  if (view.startsWith('rq')) {
    return view.toUpperCase()
  }

  return 'RQ1'
}

export default function ResearchDashboard({
  activeView,
}: {
  activeView: AppView
}): ReactElement {
  const activeRq = viewToRq(activeView)
  const content = rqContent[activeRq]

  return (
    <div className="mx-auto flex max-w-[1400px] gap-6">
      <RQNavigation activeRq={activeRq} />
      <article className="min-w-0 flex-1">
        <div className="mb-6">
          <span className="rounded-full bg-primary-soft px-3 py-1 text-xs font-semibold text-primary">
            {activeRq}
          </span>
          <h1 className="dtwo-page-title mt-3">{content.title}</h1>
          <p className="mt-3 max-w-4xl text-base leading-7 text-slate-600">
            {content.question}
          </p>
        </div>

        <ResearchTabs />

        <div className="mt-6 grid gap-6">
          <FindingCard title="Key Findings" findings={content.findings} tone="green" />

          <div className="grid gap-6 xl:grid-cols-2">
            <ResearchFigureCard
              title={`Figure ${activeRq.slice(2)}.1`}
              rq={activeRq}
              figureName={content.figureName}
              caption="Placeholder for the notebook-exported figure. The card is ready to render image or PDF previews once files are available."
            />
            <section className="dtwo-card-pad">
              <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
                <h2 className="dtwo-section-title">Result Summary</h2>
                <div className="flex gap-2">
                  <StrategyBadge strategy="FCFS" />
                  <StrategyBadge strategy="DTWO Joint" />
                </div>
              </div>
              <ResultTable columns={defaultColumns} rows={defaultRows} />
            </section>
          </div>
        </div>
      </article>
    </div>
  )
}
