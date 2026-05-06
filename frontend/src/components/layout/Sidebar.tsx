import type { ReactElement } from 'react'
import {
  BarChart3,
  Boxes,
  Database,
  FileImage,
  FlaskConical,
  Gauge,
  GitCompare,
  Layers3,
  Settings,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import type { AppView } from '../../types/navigation'

interface SidebarItem {
  id: AppView
  label: string
  icon: LucideIcon
}

interface SidebarProps {
  activeView: AppView
  onNavigate: (view: AppView) => void
}

const primaryItems: SidebarItem[] = [
  { id: 'overview', label: 'Overview', icon: Gauge },
  { id: 'simulation', label: 'Simulation', icon: Boxes },
  { id: 'comparison', label: 'Comparison', icon: GitCompare },
]

const researchItems: SidebarItem[] = [
  { id: 'rq1', label: 'RQ1 Strategy Performance', icon: BarChart3 },
  { id: 'rq2', label: 'RQ2 Congestion Predictor', icon: BarChart3 },
  { id: 'rq3', label: 'RQ3 Layout Sensitivity', icon: Layers3 },
  { id: 'rq4', label: 'RQ4 Wave Release', icon: FlaskConical },
  { id: 'rq5', label: 'RQ5 Sim-to-Real Validity', icon: FlaskConical },
  { id: 'rq6', label: 'RQ6 Scalability & Latency', icon: Gauge },
  { id: 'rq7', label: 'RQ7 Transfer Learning', icon: Layers3 },
]

const secondaryItems: SidebarItem[] = [
  { id: 'datasets', label: 'Datasets', icon: Database },
  { id: 'exported-results', label: 'Exported Results', icon: FileImage },
  { id: 'settings', label: 'Settings', icon: Settings },
]

function NavButton({
  item,
  isActive,
  onNavigate,
  compact = false,
}: {
  item: SidebarItem
  isActive: boolean
  onNavigate: (view: AppView) => void
  compact?: boolean
}): ReactElement {
  const Icon = item.icon

  return (
    <button
      type="button"
      onClick={() => onNavigate(item.id)}
      className={[
        'flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm transition',
        compact ? 'py-1.5 text-xs' : '',
        isActive
          ? 'bg-primary-soft font-semibold text-primary'
          : 'text-slate-600 hover:bg-muted-soft hover:text-foreground',
      ].join(' ')}
    >
      <Icon size={16} className="shrink-0" />
      <span className="truncate">{item.label}</span>
    </button>
  )
}

export default function Sidebar({
  activeView,
  onNavigate,
}: SidebarProps): ReactElement {
  return (
    <aside className="hidden w-[260px] shrink-0 border-r border-card-border bg-card px-4 py-5 lg:flex lg:flex-col">
      <div className="mb-8 flex items-center gap-3 px-2">
        <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary text-sm font-bold text-white">
          DT
        </div>
        <div>
          <div className="text-base font-bold tracking-normal">DTWO</div>
          <div className="text-xs text-muted">Warehouse Optimization</div>
        </div>
      </div>

      <nav className="flex flex-1 flex-col gap-6">
        <div className="space-y-1">
          {primaryItems.map((item) => (
            <NavButton
              key={item.id}
              item={item}
              isActive={activeView === item.id}
              onNavigate={onNavigate}
            />
          ))}
        </div>

        <div>
          <button
            type="button"
            onClick={() => onNavigate('research')}
            className={[
              'mb-2 flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide',
              activeView === 'research'
                ? 'bg-primary-soft text-primary'
                : 'text-muted hover:bg-muted-soft',
            ].join(' ')}
          >
            Research Results
          </button>
          <div className="space-y-1">
            {researchItems.map((item) => (
              <NavButton
                key={item.id}
                item={item}
                compact
                isActive={activeView === item.id}
                onNavigate={onNavigate}
              />
            ))}
          </div>
        </div>

        <div className="mt-auto space-y-1">
          {secondaryItems.map((item) => (
            <NavButton
              key={item.id}
              item={item}
              isActive={activeView === item.id}
              onNavigate={onNavigate}
            />
          ))}
        </div>
      </nav>
    </aside>
  )
}
