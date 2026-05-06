import type { ReactElement } from 'react'
import { useQuery } from '@tanstack/react-query'
import { fetchServices } from '../api/health'
import ServiceCard from './ServiceCard'
import StatusBanner from './StatusBanner'

function SkeletonCard(): ReactElement {
  return (
    <div className="dtwo-card flex flex-col gap-3">
      <div className="skeleton h-4 w-2/3" />
      <div className="skeleton h-3 w-1/3" />
      <div className="skeleton h-3 w-1/2" />
    </div>
  )
}

export default function Dashboard(): ReactElement {
  const { data, isLoading, isError, dataUpdatedAt } = useQuery({
    queryKey: ['services'],
    queryFn: fetchServices,
    refetchInterval: 10_000,
    retry: 3,
    retryDelay: 2000,
  })

  const services = data?.services ?? []
  const timestamp = dataUpdatedAt
    ? new Date(dataUpdatedAt).toLocaleTimeString('en-GB', { hour12: false })
    : '-'

  return (
    <div className="min-h-full flex flex-col">
      {/* ── Top bar ── */}
      <header
        className="border-b px-6 py-4 flex items-center gap-3"
        style={{ borderColor: 'var(--color-dtwo-border)' }}
      >
        <div>
          <h1 className="text-lg font-bold tracking-tight">DTWO</h1>
          <p
            className="text-xs"
            style={{ color: 'var(--color-dtwo-muted)' }}
          >
            Digital-Twin Warehouse Optimization
          </p>
        </div>
      </header>

      {/* ── Main content ── */}
      <main className="flex-1 px-6 py-6 flex flex-col gap-6 max-w-4xl w-full mx-auto">
        {/* Banner */}
        {isError ? (
          <div className="banner-error">
            ✗ Cannot reach API — is Docker running?
          </div>
        ) : (
          <StatusBanner services={services} isLoading={isLoading} />
        )}

        {/* Service grid */}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          {isLoading
            ? Array.from({ length: 4 }).map((_, i) => (
                <SkeletonCard key={i} />
              ))
            : services.map((svc) => (
                <ServiceCard key={svc.name} {...svc} />
              ))
          }
        </div>
      </main>

      {/* ── Footer ── */}
      <footer
        className="border-t px-6 py-3 flex items-center justify-between text-xs"
        style={{
          borderColor: 'var(--color-dtwo-border)',
          color: 'var(--color-dtwo-muted)'
        }}
      >
        <span>Last updated: {timestamp} UTC</span>
        <span>Auto-refresh: 10s</span>
      </footer>
    </div>
  )
}
