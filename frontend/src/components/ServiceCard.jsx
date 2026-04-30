import { Database, Server, Cpu, Monitor } from 'lucide-react'

const ICONS = {
  database: Database,
  server:   Server,
  cpu:      Cpu,
  monitor:  Monitor,
}

const STATUS_CONFIG = {
  ok: {
    dot:   'status-dot status-dot-ok',
    label: 'status-label-ok',
    text:  'Operational',
  },
  error: {
    dot:   'status-dot status-dot-error',
    label: 'status-label-error',
    text:  'Degraded',
  },
  loading: {
    dot:   'status-dot status-dot-loading',
    label: 'status-label-loading',
    text:  'Checking...',
  },
}

export default function ServiceCard({ name, icon, status, detail, version }) {

  console.log({ name, icon, status, detail, version });

  const Icon   = ICONS[icon] ?? Server
  const config = STATUS_CONFIG[status] ?? STATUS_CONFIG.loading

  return (
    <div className="dtwo-card flex flex-col gap-3">
      {/* Header row */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <Icon
            size={18}
            className="shrink-0"
            style={{ color: 'var(--color-dtwo-muted)' }}
          />
          <span className="font-semibold text-sm">{name}</span>
        </div>
        {/* <span className="version-badge">{version}</span> */}
      </div>

      {/* Status row */}
      <div className="flex items-center gap-2">
        <span className={config.dot} />
        <span className={config.label}>{config.text}</span>
      </div>

      {/* Detail text */}
      <p className="text-xs" style={{ color: 'var(--color-dtwo-muted)' }}>
        {detail}
      </p>
    </div>
  )
}
