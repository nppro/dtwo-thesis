import type { ReactElement } from 'react'
import { Box, Route, ShieldAlert, Thermometer, Warehouse } from 'lucide-react'
import { CongestionLegend } from './CongestionLegend'

const layerToggles = [
  { label: 'Heatmap', icon: Thermometer, active: true },
  { label: 'Picker routes', icon: Route, active: true },
  { label: 'Blocked zones', icon: ShieldAlert, active: false },
  { label: 'SKU density', icon: Box, active: true },
] as const

interface SimulationPanelProps {
  title?: string
  accent?: 'blue' | 'green' | 'red'
}

export function SimulationPanel({
  title = '3D Warehouse Simulation',
  accent = 'blue',
}: SimulationPanelProps): ReactElement {
  const accentClass = {
    blue: 'text-primary bg-primary-soft',
    green: 'text-success bg-success-soft',
    red: 'text-danger bg-danger-soft',
  }[accent]

  return (
    <section className="dtwo-card overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-card-border px-5 py-4">
        <div>
          <h2 className="text-base font-semibold text-foreground">{title}</h2>
          <p className="text-sm text-muted">Canvas-ready viewport with live optimization overlays</p>
        </div>
        <CongestionLegend />
      </div>

      <div className="grid gap-4 p-5 lg:grid-cols-[1fr_220px]">
        <div className="relative min-h-[320px] overflow-hidden rounded-xl border border-card-border bg-slate-100 md:min-h-[460px]">
          <div className="absolute inset-5 grid grid-cols-8 grid-rows-5 gap-2">
            {Array.from({ length: 40 }).map((_, index) => {
              const level =
                index % 13 === 0
                  ? 'heatmap-very-high'
                  : index % 7 === 0
                    ? 'heatmap-high'
                    : index % 5 === 0
                      ? 'heatmap-medium'
                      : index % 3 === 0
                        ? 'heatmap-low'
                        : 'heatmap-neutral'

              return (
                <div
                  key={index}
                  className={`rounded-lg border border-white/80 ${level} opacity-75`}
                />
              )
            })}
          </div>
          <div className="absolute left-6 top-6 rounded-xl bg-card/90 p-3 shadow-card">
            <Warehouse className={accentClass} size={28} />
          </div>
          <div className="absolute bottom-6 left-6 right-6 rounded-xl border border-card-border bg-card/95 p-4">
            <p className="text-sm font-semibold text-foreground">React Three Fiber mount point</p>
            <p className="mt-1 text-xs text-muted">
              Replace this preview with the existing Canvas scene when the 3D module is added.
            </p>
          </div>
        </div>

        <div className="space-y-3">
          <p className="text-xs font-semibold uppercase tracking-wide text-muted">
            Layers
          </p>
          {layerToggles.map(({ label, icon: Icon, active }) => (
            <label
              key={label}
              className="flex items-center justify-between rounded-xl border border-card-border bg-card px-3 py-3 text-sm font-medium text-slate-700"
            >
              <span className="flex items-center gap-2">
                <Icon size={16} className={active ? 'text-primary' : 'text-muted'} />
                {label}
              </span>
              <input type="checkbox" defaultChecked={active} className="h-4 w-4 accent-primary" />
            </label>
          ))}
        </div>
      </div>
    </section>
  )
}
