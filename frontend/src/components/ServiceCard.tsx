import { Cpu, Database, Monitor, Server } from 'lucide-react'
import type { Service, ServiceIcon, ServiceStatus } from '../api/health'

const ICONS: Record<ServiceIcon, typeof Server> = {
  database: Database,
  server: Server,
  cpu: Cpu,
  monitor: Monitor,
}

const STATUS_CONFIG: Record<
  ServiceStatus,
  { dot: string; label: string; text: string }
> = {
  ok: {
    dot: 'status-dot status-dot-ok',
    label: 'status-label-ok',
    text: 'Operational',
  },
  error: {
    dot: 'status-dot status-dot-error',
    label: 'status-label-error',
    text: 'Degraded',
  },
  loading: {
    dot: 'status-dot status-dot-loading',
    label: 'status-label-loading',
    text: 'Checking...',
  },
}

export default function ServiceCard({ name, icon, status, detail, version }: Service) {
  const Icon = ICONS[icon] ?? Server
  const config = STATUS_CONFIG[status] ?? STATUS_CONFIG.loading

  return (
    <div className="dtwo-card flex flex-col gap-3">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <Icon
            size={18}
            className="shrink-0"
            style={{ color: 'var(--color-dtwo-muted)' }}
          />
          <span className="font-semibold text-sm">{name}</span>
        </div>
        <span className="version-badge">{version}</span>
      </div>

      <div className="flex items-center gap-2">
        <span className={config.dot} />
        <span className={config.label}>{config.text}</span>
      </div>

      <p className="text-xs" style={{ color: 'var(--color-dtwo-muted)' }}>
        {detail}
      </p>
    </div>
  )
}
