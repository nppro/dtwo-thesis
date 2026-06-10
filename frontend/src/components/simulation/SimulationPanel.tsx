import { useEffect, useMemo, useState, useRef, type ReactElement } from 'react'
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
import { warehouseApi }       from '../../services/modules/WarehouseApiService'
import type { LayerVisibility, StorageLocationResult, AisleSegmentCongestion, RouteWaypoint } from '../../types/warehouse'

const MAX_OPERATOR_ID = 22

interface SegmentCoords {
  x_start_cm: number
  y_start_cm: number
  x_end_cm:   number
  y_end_cm:   number
}

interface SelectedPickerInfo {
  segLabel:     string
  occupancy:    number
  blockingProb: number
}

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
  const [selectedPicker, setSelectedPicker] = useState<SelectedPickerInfo | null>(null)
  const [pickerRoutes, setPickerRoutes] = useState<RouteWaypoint[][]>([])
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

  // Segment coordinate cache — WS state_update messages omit x/y coordinates,
  // so we remember them from the first successful poll response. Stored in a
  // ref so the cache survives re-renders without triggering them.
  const segmentCoordCacheRef = useRef<Map<string, SegmentCoords>>(new Map())

  useEffect(() => {
    if (!polledCongestion?.segments) return
    const cache = segmentCoordCacheRef.current
    for (const seg of polledCongestion.segments) {
      cache.set(seg.segment_label, {
        x_start_cm: seg.x_start_cm,
        y_start_cm: seg.y_start_cm,
        x_end_cm:   seg.x_end_cm,
        y_end_cm:   seg.y_end_cm,
      })
    }
  }, [polledCongestion])

  // Prefer live WS data (enriched with cached coordinates); fall back to
  // polled snapshot; default to null (pre-wave → pickers idle in staging)
  const congestionData: readonly AisleSegmentCongestion[] | null = useMemo(() => {
    if (wsState?.pickers_in_aisles) {
      const cache = segmentCoordCacheRef.current
      return wsState.pickers_in_aisles.map((ws): AisleSegmentCongestion => {
        const coords = cache.get(ws.segment_label)
        return {
          ...ws,
          x_start_cm: coords?.x_start_cm ?? 0,
          y_start_cm: coords?.y_start_cm ?? 0,
          x_end_cm:   coords?.x_end_cm   ?? 0,
          y_end_cm:   coords?.y_end_cm   ?? 0,
          was_blocked: ws.blocking_probability > 0.7,
          heat_level: ws.blocking_probability < 0.3 ? 'low'
                    : ws.blocking_probability < 0.7 ? 'medium' : 'high',
        }
      })
    }
    return polledCongestion?.segments ?? null
  }, [wsState, polledCongestion])

  // Fetch picker routes for operators 1–22 when a run is selected.
  // Promise.allSettled — not every operator participates in every run.
  useEffect(() => {
    setPickerRoutes([])
    setSelectedPicker(null)
    if (!runUuid) return
    let cancelled = false

    const operatorIds = Array.from({ length: MAX_OPERATOR_ID }, (_, i) => i + 1)
    Promise.allSettled(operatorIds.map(id => warehouseApi.getPickerRoute(runUuid, id)))
      .then(results => {
        if (cancelled) return
        const routes = results
          .filter((r): r is PromiseFulfilledResult<RouteWaypoint[]> => r.status === 'fulfilled')
          .map(r => r.value)
          .filter(waypoints => waypoints.length > 0)
        setPickerRoutes(routes)
      })

    return () => { cancelled = true }
  }, [runUuid])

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
    setSelectedPicker({ segLabel: seg, occupancy: occ, blockingProb: prob })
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
          pickerRoutes={pickerRoutes}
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

        {/* Selected picker info card — bottom-right, above the camera hint */}
        {selectedPicker && (
          <div className="absolute bottom-12 right-3 z-20 rounded-xl border border-white/70 bg-white/80 p-3 text-xs shadow-md backdrop-blur-md">
            <p className="font-semibold text-foreground">{selectedPicker.segLabel}</p>
            <p className="text-slate-600">Occupancy: {selectedPicker.occupancy}</p>
            <p className="text-slate-600">
              Blocking prob: {(selectedPicker.blockingProb * 100).toFixed(1)}%
            </p>
            <span
              className={`mt-1 inline-block rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${
                selectedPicker.blockingProb >= 0.7
                  ? 'bg-red-100 text-red-700'
                  : selectedPicker.blockingProb >= 0.3
                    ? 'bg-amber-100 text-amber-700'
                    : 'bg-emerald-100 text-emerald-700'
              }`}
            >
              {selectedPicker.blockingProb >= 0.7
                ? 'high'
                : selectedPicker.blockingProb >= 0.3
                  ? 'medium'
                  : 'low'}
            </span>
            <button
              type="button"
              onClick={() => setSelectedPicker(null)}
              className="mt-1 block text-muted hover:text-slate-700"
            >
              ✕ close
            </button>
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
