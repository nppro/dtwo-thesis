import { useQuery } from '@tanstack/react-query'
import { fetchServices, type ServicesResponse } from '../api/health'
import ServiceCard from './ServiceCard'
import StatusBanner from './StatusBanner'

function SkeletonCard() {
  return (
    <div className="dtwo-card flex flex-col gap-3">
      <div className="skeleton h-4 w-2/3" />
      <div className="skeleton h-3 w-1/3" />
      <div className="skeleton h-3 w-1/2" />
    </div>
  )
}

export default function Dashboard() {
  const { data, isLoading, isError, dataUpdatedAt } = useQuery<ServicesResponse, Error>({
    queryKey: ['services'],
    queryFn: fetchServices,
    refetchInterval: 10_000,
    retry: 3,
    retryDelay: 2000,
  })

  const services = data?.services ?? []
  const timestamp = dataUpdatedAt
    ? new Date(dataUpdatedAt).toLocaleTimeString('en-GB', { hour12: false })
    : '—'

  return (
    <div className="min-h-full flex flex-col">
      <header
        className="border-b px-6 py-4 flex items-center gap-3"
        style={{ borderColor: 'var(--color-dtwo-border)' }}
      >
        <div>
          <h1 className="text-lg font-bold tracking-tight">DTWO</h1>
          <p className="text-xs" style={{ color: 'var(--color-dtwo-muted)' }}>
            Digital-Twin Warehouse Optimization
          </p>
        </div>
      </header>

      <main className="flex-1 px-6 py-6 flex flex-col gap-6 max-w-4xl w-full mx-auto">
        {isError ? (
          <div className="banner-error">✗ Cannot reach API — is Docker running?</div>
        ) : (
          <StatusBanner services={services} isLoading={isLoading} />
        )}

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          {isLoading
            ? Array.from({ length: 4 }).map((_, index) => <SkeletonCard key={index} />)
            : services.map((service) => <ServiceCard key={service.name} {...service} />)}
        </div>
      </main>

      <footer
        className="border-t px-6 py-3 flex items-center justify-between text-xs"
        style={{
          borderColor: 'var(--color-dtwo-border)',
          color: 'var(--color-dtwo-muted)',
        }}
      >
        <span>Last updated: {timestamp} UTC</span>
        <span>Auto-refresh: 10s</span>
      </footer>
    </div>
  )
}
