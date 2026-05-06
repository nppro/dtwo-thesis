import type { ReactElement } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  AlertTriangle,
  Boxes,
  Clock3,
  Gauge,
  Network,
  TimerReset,
  TrendingUp,
} from 'lucide-react'
import { fetchServices } from '../../api/health'
import ServiceCard from '../ServiceCard'
import StatusBanner from '../StatusBanner'
import { SimulationPanel } from '../simulation/SimulationPanel'
import { MetricCard } from '../ui/MetricCard'
import { ResultTable } from '../ui/ResultTable'
import { StrategyBadge } from '../ui/StrategyBadge'

function SkeletonCard(): ReactElement {
  return (
    <div className="dtwo-card-pad flex flex-col gap-3">
      <div className="skeleton h-4 w-2/3" />
      <div className="skeleton h-3 w-1/3" />
      <div className="skeleton h-3 w-1/2" />
    </div>
  )
}

const comparisonRows = [
  {
    strategy: 'FCFS',
    fulfillment: '184.2 min',
    congestion: '0.71',
    throughput: '412 orders/h',
  },
  {
    strategy: 'Sequential',
    fulfillment: '151.8 min',
    congestion: '0.54',
    throughput: '486 orders/h',
  },
  {
    strategy: 'DTWO Joint',
    fulfillment: '119.6 min',
    congestion: '0.38',
    throughput: '571 orders/h',
  },
]

const comparisonColumns = [
  { key: 'strategy', label: 'Strategy' },
  { key: 'fulfillment', label: 'Fulfillment', align: 'right' },
  { key: 'congestion', label: 'Congestion', align: 'right' },
  { key: 'throughput', label: 'Throughput', align: 'right' },
] as const

export default function OverviewDashboard(): ReactElement {
  const { data, isLoading, isError } = useQuery({
    queryKey: ['services'],
    queryFn: fetchServices,
    refetchInterval: 10_000,
    retry: 3,
    retryDelay: 2000,
  })

  const services = data?.services ?? []

  return (
    <div className="mx-auto flex w-full max-w-[1600px] flex-col gap-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="dtwo-page-title">Overview Dashboard</h1>
          <p className="mt-2 max-w-3xl text-sm leading-6 text-muted">
            Live operational summary for the DTWO thesis demo, combining
            warehouse flow KPIs, simulation status, and strategy-level results.
          </p>
        </div>
        <StrategyBadge strategy="DTWO Joint" />
      </div>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard
          icon={Clock3}
          label="Fulfillment Time"
          value="119.6 min"
          comparison="-35.1%"
          trend="positive"
        />
        <MetricCard
          icon={Network}
          label="Congestion Index"
          value="0.38"
          comparison="-46.5%"
          trend="positive"
        />
        <MetricCard
          icon={TrendingUp}
          label="Throughput"
          value="571/h"
          comparison="+38.6%"
          trend="positive"
        />
        <MetricCard
          icon={TimerReset}
          label="Re-planning Latency"
          value="184 ms"
          comparison="stable"
          trend="neutral"
        />
      </div>

      <div className="grid gap-6 xl:grid-cols-[1fr_360px]">
        <SimulationPanel />

        <div className="flex flex-col gap-6">
          <section className="dtwo-card-pad">
            <div className="flex items-center gap-2">
              <Gauge size={18} className="text-primary" />
              <h2 className="text-base font-semibold">Live Metrics</h2>
            </div>
            <div className="mt-5 space-y-4">
              {[
                ['Active pickers', '24'],
                ['Open waves', '7'],
                ['Blocked aisles', '2'],
                ['SKU density variance', '0.19'],
              ].map(([label, value]) => (
                <div key={label} className="flex items-center justify-between">
                  <span className="text-sm text-muted">{label}</span>
                  <span className="font-mono text-sm font-semibold">{value}</span>
                </div>
              ))}
            </div>
          </section>

          <section className="dtwo-card-pad">
            <div className="flex items-center gap-2">
              <AlertTriangle size={18} className="text-warning" />
              <h2 className="text-base font-semibold">Alerts</h2>
            </div>
            <div className="mt-4 space-y-3">
              <p className="rounded-xl bg-warning-soft px-3 py-2 text-sm text-warning">
                Zone B-04 approaching high congestion threshold.
              </p>
              <p className="rounded-xl bg-primary-soft px-3 py-2 text-sm text-primary">
                Re-optimization completed for Wave 18.
              </p>
            </div>
          </section>

          <section className="dtwo-card-pad">
            <div className="mb-4 flex items-center gap-2">
              <Boxes size={18} className="text-primary" />
              <h2 className="text-base font-semibold">System Health</h2>
            </div>
            {isError ? (
              <div className="banner-error">Cannot reach API. Check backend availability.</div>
            ) : (
              <StatusBanner services={services} isLoading={isLoading} />
            )}
            <div className="mt-4 grid gap-3">
              {isLoading
                ? Array.from({ length: 3 }).map((_, index) => (
                    <SkeletonCard key={index} />
                  ))
                : services.slice(0, 3).map((service) => (
                    <ServiceCard key={service.name} {...service} />
                  ))}
            </div>
          </section>
        </div>
      </div>

      <section className="dtwo-card-pad">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="dtwo-section-title">Strategy Comparison</h2>
            <p className="dtwo-caption mt-1">Notebook-exported result targets shown as dashboard values.</p>
          </div>
        </div>
        <ResultTable columns={comparisonColumns} rows={comparisonRows} />
      </section>
    </div>
  )
}
