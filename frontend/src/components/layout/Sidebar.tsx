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
  collapsed?: boolean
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
  collapsed = false,
}: {
  item: SidebarItem
  isActive: boolean
  onNavigate: (view: AppView) => void
  compact?: boolean
  collapsed?: boolean
}): ReactElement {
  const Icon = item.icon

  return (
    <button
      type="button"
      onClick={() => onNavigate(item.id)}
      title={collapsed ? item.label : undefined}
      className={[
        'flex w-full items-center rounded-lg text-left text-sm transition',
        collapsed ? 'justify-center px-2 py-2' : 'gap-3 px-3 py-2',
        compact && !collapsed ? 'py-1.5 text-xs' : '',
        isActive
          ? 'bg-primary-soft font-semibold text-primary'
          : 'text-slate-600 hover:bg-muted-soft hover:text-foreground',
      ].join(' ')}
    >
      <Icon size={16} className="shrink-0" />
      {!collapsed && <span className="truncate">{item.label}</span>}
    </button>
  )
}

export default function Sidebar({
  activeView,
  onNavigate,
  collapsed = false,
}: SidebarProps): ReactElement {
  return (
    <aside
      className={[
        'hidden shrink-0 border-r border-card-border bg-card py-5 transition-[width,padding] duration-200 lg:flex lg:flex-col',
        collapsed ? 'w-[72px] px-3' : 'w-[260px] px-4',
      ].join(' ')}
    >
      <div className={['mb-8 flex items-center gap-3 px-2', collapsed ? 'justify-center' : ''].join(' ')}>
        <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary text-sm font-bold text-white">
          DT
        </div>
        {!collapsed && <div>
          <div className="text-base font-bold tracking-normal">DTWO</div>
          <div className="text-xs text-muted">Warehouse Optimization</div>
        </div>}
      </div>

      <nav className={['flex flex-1 flex-col', collapsed ? 'gap-3' : 'gap-6'].join(' ')}>
        <div className="space-y-1">
          {primaryItems.map((item) => (
            <NavButton
              key={item.id}
              item={item}
              isActive={activeView === item.id}
              onNavigate={onNavigate}
              collapsed={collapsed}
            />
          ))}
        </div>

        <div className={collapsed ? 'space-y-1 border-t border-card-border pt-3' : ''}>
          <button
            type="button"
            onClick={() => onNavigate('research')}
            title={collapsed ? 'Research Results' : undefined}
            className={[
              'mb-2 flex w-full items-center rounded-lg text-left text-xs font-semibold uppercase tracking-wide',
              collapsed ? 'justify-center px-2 py-2' : 'justify-between px-3 py-2',
              activeView === 'research'
                ? 'bg-primary-soft text-primary'
                : 'text-muted hover:bg-muted-soft',
            ].join(' ')}
          >
            {collapsed ? <BarChart3 size={16} /> : 'Research Results'}
          </button>
          <div className="space-y-1">
            {researchItems.map((item) => (
              <NavButton
                key={item.id}
                item={item}
                compact
                isActive={activeView === item.id}
                onNavigate={onNavigate}
                collapsed={collapsed}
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
              collapsed={collapsed}
            />
          ))}
        </div>
      </nav>
    </aside>
  )
}
