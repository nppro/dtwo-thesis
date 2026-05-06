import type { ReactElement } from 'react'
import type { ServiceHealth } from '../types/health'

export interface StatusBannerProps {
  services: ServiceHealth[]
  isLoading: boolean
}

export default function StatusBanner({
  services,
  isLoading,
}: StatusBannerProps): ReactElement {
  if (isLoading) {
    return (
      <div className="banner-warn">
        ◌ Checking system status...
      </div>
    )
  }

  const degraded = services.filter((service) => service.status === 'error')

  if (degraded.length > 0) {
    return (
      <div className="banner-error">
        ✗ System Degraded —{' '}
        <strong>{degraded.length}</strong> service(s) affected:{' '}
        {degraded.map((service) => service.name).join(', ')}
      </div>
    )
  }

  return (
    <div className="banner-ok">
      ✓ All Systems Operational
    </div>
  )
}
