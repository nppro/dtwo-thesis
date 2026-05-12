import { useEffect, useState, useRef, type ReactElement } from 'react'
import { Activity, Box, ChevronDown, ChevronUp, Layers, Route, ShieldAlert, Thermometer } from 'lucide-react'
import { CongestionLegend }   from './CongestionLegend'
import { WarehouseCanvas }    from './WarehouseCanvas'
import { SimRunSelector }     from './ui/SimRunSelector'
import { LiveMetricsStrip }   from './ui/LiveMetricsStrip'
import { BottleneckPanel }    from './ui/BottleneckPanel'
import { ItemSearchBox }      from './ui/ItemSearchBox'
import { SelectedItemPanel }  from './ui/SelectedItemPanel'
import { AlertToasts }        from './ui/AlertToasts'
import { useSimulationWebSocket } from '../../hooks/useSimulationWebSocket'
import { useCongestion }      from '../../hooks/useCongestion'
import { SceneManager }       from './scene/SceneManager'
import type { LayerVisibility, StorageLocationResult, AisleSegmentCongestion } from '../../types/warehouse'

interface SimulationPanelProps {
  title?:  string
  /** Legacy prop kept for backward compat with ComparisonDashboard — currently unused */
  accent?: 'blue' | 'green' | 'red'
  focusMode?: boolean
}

export function SimulationPanel({
  title = 'Live Warehouse Digital Twin',
  accent: _accent,   // accepted but not used in the 3D panel
  focusMode = false,
}: SimulationPanelProps): ReactElement {
  const [runUuid,  setRunUuid]  = useState<string | null>(null)
  const layout = 'Z1.0'
  const [layers,   setLayers]   = useState<LayerVisibility>({
    heatmap:      true,
    pickerRoutes: true,
    blockedZones: false,
    skuDensity:   true,
    navLayer:     false,
    accessPoints: true,
  })
  const [selected, setSelected] = useState<StorageLocationResult | null>(null)
  const [controlsOpen, setControlsOpen] = useState(true)
  const [metricsOpen, setMetricsOpen] = useState(false)
  const [bottlenecksOpen, setBottlenecksOpen] = useState(false)

  const sceneManagerRef = useRef<SceneManager | null>(null)

  useEffect(() => {
    if (!focusMode) return
    const resize = window.setTimeout(() => {
      window.dispatchEvent(new Event('resize'))
    }, 240)
    return () => window.clearTimeout(resize)
  }, [focusMode])

  const { wsState, alerts, isConnected } = useSimulationWebSocket(runUuid)

  // Fallback poll when WebSocket is not connected
  const { data: polledCongestion } = useCongestion(runUuid, !isConnected)

  // Prefer live WS data; fall back to polled snapshot; default to null
  const congestionData: readonly AisleSegmentCongestion[] | null =
    (wsState?.pickers_in_aisles as unknown as readonly AisleSegmentCongestion[]) ??
    polledCongestion?.segments ??
    null

  function toggleLayer(key: keyof LayerVisibility): void {
    setLayers(prev => ({ ...prev, [key]: !prev[key] }))
  }

  const layerConfig: Array<{
    key: keyof LayerVisibility
    label: string
    icon: React.ElementType
  }> = [
    { key: 'heatmap',      label: 'Heatmap',       icon: Thermometer },
    { key: 'pickerRoutes', label: 'Picker routes',  icon: Route       },
    { key: 'blockedZones', label: 'Blocked zones',  icon: ShieldAlert },
    { key: 'skuDensity',   label: 'SKU density',    icon: Box         },
  ]

  function handleCellSelect(label: string, rackId: string): void {
    console.log('cell selected', label, rackId)
    // SelectedItemPanel populated once a search selects a full StorageLocationResult
  }

  function handlePickerSelect(seg: string, occ: number, prob: number): void {
    console.log('picker selected', seg, occ, prob)
  }

  function handleAccessPointClick(label: string, belowY: number, aboveY: number): void {
    console.log('access point clicked', label, belowY, aboveY)
  }

  return (
    <section className={focusMode ? 'relative flex min-h-0 flex-1 overflow-hidden bg-[#fafafa]' : 'dtwo-card overflow-hidden'}>
      {/* Header */}
      {!focusMode && (
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-card-border px-5 py-4">
          <div>
            <h2 className="text-base font-semibold text-foreground">{title}</h2>
            <p className="text-sm text-muted">
              {isConnected
                ? 'Live stream active'
                : runUuid
                  ? 'Polling fallback'
                  : 'Select a run to begin'}
            </p>
          </div>
          <div className="flex items-center gap-3">
            <SimRunSelector selected={runUuid} onSelect={setRunUuid} />
            <CongestionLegend />
          </div>
        </div>
      )}

      {/* Toolbar: layer toggles + metrics strip (compact bar above canvas) */}
      {!focusMode && (
        <div className="flex flex-wrap items-center gap-2 border-b border-card-border bg-white px-5 py-2">
          <span className="text-xs font-semibold uppercase tracking-wide text-muted">Layers</span>
          {layerConfig.map(({ key, label, icon: Icon }) => (
            <label
              key={key}
              className={`flex cursor-pointer items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-medium transition ${
                layers[key]
                  ? 'border-primary/40 bg-primary/5 text-primary'
                  : 'border-card-border text-muted hover:bg-slate-50'
              }`}
            >
              <Icon size={13} />
              {label}
              <input
                type="checkbox"
                checked={layers[key]}
                onChange={() => toggleLayer(key)}
                className="sr-only"
              />
            </label>
          ))}
          {runUuid && (
            <div className="ml-auto">
              <LiveMetricsStrip runUuid={runUuid} />
            </div>
          )}
        </div>
      )}

      {/* Three.js canvas — full width, tall */}
      <div
        className="relative min-h-0 flex-1 overflow-hidden bg-[#fafafa]"
        style={focusMode ? undefined : { height: 'calc(100vh - 260px)', minHeight: '560px' }}
      >
        <WarehouseCanvas
          runUuid={runUuid}
          layoutVersion={layout}
          layerVisibility={layers}
          congestionData={congestionData}
          onCellSelect={handleCellSelect}
          onPickerSelect={handlePickerSelect}
          onAccessPointClick={handleAccessPointClick}
          sceneManagerRef={sceneManagerRef}
        />

        {/* Search overlay (top-left inside canvas) */}
        <div className="absolute left-3 top-3 z-20">
          <ItemSearchBox sceneManagerRef={sceneManagerRef} />
        </div>

        {focusMode && (
          <div className="absolute right-3 top-3 z-20 flex max-w-[calc(100%-1.5rem)] flex-col items-end gap-2">
            <button
              type="button"
              onClick={() => setControlsOpen(open => !open)}
              className="inline-flex h-9 w-9 items-center justify-center rounded-full border border-white/70 bg-white/70 text-slate-600 shadow-sm backdrop-blur-md transition hover:bg-white/90"
              aria-label={controlsOpen ? 'Collapse simulation controls' : 'Expand simulation controls'}
            >
              <Layers size={17} />
            </button>
            {controlsOpen && (
              <div className="w-[min(740px,calc(100vw-7rem))] rounded-xl border border-white/70 bg-white/75 p-2 shadow-lg shadow-slate-900/10 backdrop-blur-md">
                <div className="flex flex-wrap items-center gap-2">
                  <SimRunSelector selected={runUuid} onSelect={setRunUuid} />
                  <CongestionLegend />
                </div>
                <div className="mt-2 flex flex-wrap items-center gap-1.5">
                  <span className="mr-1 text-xs font-semibold uppercase tracking-wide text-slate-500">Layers</span>
                  {layerConfig.map(({ key, label, icon: Icon }) => (
                    <label
                      key={key}
                      className={`flex cursor-pointer items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-medium transition ${
                        layers[key]
                          ? 'border-primary/40 bg-primary/10 text-primary'
                          : 'border-white/70 bg-white/45 text-slate-500 hover:bg-white/80'
                      }`}
                    >
                      <Icon size={13} />
                      {label}
                      <input
                        type="checkbox"
                        checked={layers[key]}
                        onChange={() => toggleLayer(key)}
                        className="sr-only"
                      />
                    </label>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}

        {focusMode && runUuid && (
          <div className="absolute bottom-12 right-3 z-20 flex flex-col items-end gap-2">
            <button
              type="button"
              onClick={() => setMetricsOpen(open => !open)}
              className="inline-flex h-9 items-center gap-2 rounded-full border border-white/70 bg-white/70 px-3 text-xs font-medium text-slate-600 shadow-sm backdrop-blur-md transition hover:bg-white/90"
              aria-label={metricsOpen ? 'Collapse run metrics' : 'Expand run metrics'}
            >
              <Activity size={15} />
              {metricsOpen ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
            </button>
            {metricsOpen && (
              <div className="rounded-xl border border-white/70 bg-white/75 p-2 shadow-lg shadow-slate-900/10 backdrop-blur-md">
                <LiveMetricsStrip runUuid={runUuid} />
              </div>
            )}
          </div>
        )}

        {/* Camera controls hint — light style for white background */}
        <div className="absolute bottom-3 right-3 z-10 rounded-lg bg-white/70 px-2 py-1 text-xs text-slate-400 shadow-sm ring-1 ring-white/70 backdrop-blur-md">
          Drag=orbit · Wheel=zoom · T/P/I=views · N=nav · R=rotate
        </div>

        {/* Bottleneck panel — bottom-left overlay */}
        {wsState && focusMode && (
          <div className="absolute bottom-3 left-3 z-20 flex flex-col items-start gap-2">
            <button
              type="button"
              onClick={() => setBottlenecksOpen(open => !open)}
              className="inline-flex h-9 items-center gap-2 rounded-full border border-white/70 bg-white/70 px-3 text-xs font-medium text-slate-600 shadow-sm backdrop-blur-md transition hover:bg-white/90"
              aria-label={bottlenecksOpen ? 'Collapse bottlenecks' : 'Expand bottlenecks'}
            >
              <ShieldAlert size={15} />
              {bottlenecksOpen ? <ChevronDown size={14} /> : <ChevronUp size={14} />}
            </button>
            {bottlenecksOpen && (
              <div className="rounded-xl border border-white/70 bg-white/75 p-2 shadow-lg shadow-slate-900/10 backdrop-blur-md">
                <BottleneckPanel segments={[...wsState.pickers_in_aisles]} />
              </div>
            )}
          </div>
        )}
        {wsState && !focusMode && (
          <div className="absolute bottom-3 left-3 z-10">
            <BottleneckPanel segments={[...wsState.pickers_in_aisles]} />
          </div>
        )}

        {/* Alert toasts */}
        <AlertToasts alerts={alerts} />
      </div>

      {/* Slide-in detail panel */}
      <SelectedItemPanel selection={selected} onClose={() => setSelected(null)} />
    </section>
  )
}
