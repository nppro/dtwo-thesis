import { Activity, Boxes, Pause, Play, Wifi, WifiOff } from 'lucide-react'
import { useEffect, useMemo, useState, type ReactElement } from 'react'
import { useWarehouseScene } from '../../hooks/useWarehouseScene'
import type { DynamicCellState, SceneCellItem, WarehouseLevel } from '../../types/warehouseScene'
import { flattenCells, type RenderCell } from '../simulation/sceneRenderUtils'
import { LayerControls } from '../simulation/LayerControls'
import { LevelSelector } from '../simulation/LevelSelector'
import { SceneErrorCard } from '../simulation/SceneErrorCard'
import { SceneLoadingOverlay } from '../simulation/SceneLoadingOverlay'
import { SimulationStatusPanel } from '../simulation/SimulationStatusPanel'
import { WarehouseCanvas } from '../simulation/WarehouseCanvas'
import { WaveSelector } from '../simulation/WaveSelector'
import { CongestionLegend } from '../simulation/CongestionLegend'

function formatSeconds(totalSeconds: number): string {
  const minutes = Math.floor(totalSeconds / 60)
  const seconds = totalSeconds % 60
  return `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`
}

function findSelectedCell(
  cellsByLevel: Readonly<Record<string, readonly SceneCellItem[]>>,
  mapper: ReturnType<typeof useWarehouseScene>['mapper'],
  dynamicStatusById: Readonly<Record<string, DynamicCellState>>,
  selectedCellId: string | null,
): RenderCell | null {
  if (!mapper || !selectedCellId) return null
  return flattenCells(cellsByLevel, mapper, dynamicStatusById).find((cell) => cell.id === selectedCellId) ?? null
}

function statusClass(status: string): string {
  if (status === 'occupied') return 'bg-success-soft text-success'
  if (status === 'blocked') return 'bg-danger-soft text-danger'
  if (status === 'reserved') return 'bg-warning-soft text-warning'
  return 'bg-primary-soft text-primary'
}

interface SelectedCellDrawerProps {
  readonly cell: RenderCell | null
  readonly open: boolean
  readonly onClose: () => void
}

function SelectedCellDrawer({ cell, open, onClose }: SelectedCellDrawerProps): ReactElement | null {
  if (!open) return null

  return (
    <aside className="absolute bottom-0 right-0 top-0 z-30 w-full max-w-sm border-l border-slate-200 bg-white/96 p-5 shadow-2xl backdrop-blur">
      <div className="mb-5 flex items-start justify-between">
        <div>
          <p className="text-xs font-bold uppercase tracking-wide text-slate-500">Selected cell</p>
          <h2 className="mt-1 text-xl font-bold text-slate-950">{cell?.id ?? 'No cell selected'}</h2>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs font-bold text-slate-600 hover:bg-slate-50"
        >
          Close
        </button>
      </div>

      {cell ? (
        <div className="space-y-4">
          <span className={`inline-flex rounded-full px-2.5 py-1 text-xs font-bold ${statusClass(String(cell.status))}`}>
            {String(cell.status)}
          </span>
          <dl className="grid grid-cols-2 gap-3 text-sm">
            <div className="rounded-xl bg-slate-50 p-3">
              <dt className="text-xs text-slate-500">Level</dt>
              <dd className="mt-1 font-bold text-slate-900">Z{cell.level}.0</dd>
            </div>
            <div className="rounded-xl bg-slate-50 p-3">
              <dt className="text-xs text-slate-500">Item</dt>
              <dd className="mt-1 font-bold text-slate-900">{cell.itemId ?? 'None'}</dd>
            </div>
            <div className="rounded-xl bg-slate-50 p-3">
              <dt className="text-xs text-slate-500">Shelf row</dt>
              <dd className="mt-1 font-bold text-slate-900">{cell.cell.shelf_row ?? cell.cell.shelf_id ?? 'Backend value missing'}</dd>
            </div>
            <div className="rounded-xl bg-slate-50 p-3">
              <dt className="text-xs text-slate-500">Zone</dt>
              <dd className="mt-1 font-bold text-slate-900">{cell.cell.zone ?? cell.cell.aisle_id ?? 'Backend value missing'}</dd>
            </div>
          </dl>
          <div className="rounded-2xl border border-slate-200 p-4">
            <p className="text-xs font-bold uppercase tracking-wide text-slate-500">Coordinates cm</p>
            <p className="mt-2 font-mono text-xs text-slate-700">
              x {cell.cell.cx ?? cell.cell.x ?? 0}, y {cell.cell.cy ?? cell.cell.y ?? 0}, z {cell.cell.cz ?? cell.cell.z ?? 0}
            </p>
          </div>
          <div className="rounded-2xl border border-slate-200 p-4">
            <p className="text-xs font-bold uppercase tracking-wide text-slate-500">Dimensions world units</p>
            <p className="mt-2 font-mono text-xs text-slate-700">
              {cell.size.map((value) => value.toFixed(2)).join(' x ')}
            </p>
          </div>
        </div>
      ) : (
        <p className="text-sm text-slate-600">Select an occupied item or enable empty slots to inspect storage coordinates.</p>
      )}
    </aside>
  )
}

export default function WarehouseDashboardPage(): ReactElement {
  const sceneState = useWarehouseScene()
  const [isRunning, setIsRunning] = useState(true)
  const [simulationSeconds, setSimulationSeconds] = useState(47 * 60 + 12)
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [searchTerm, setSearchTerm] = useState('')

  useEffect(() => {
    if (!isRunning) return undefined
    const intervalId = window.setInterval(() => {
      setSimulationSeconds((value) => value + 1)
    }, 1000)
    return () => window.clearInterval(intervalId)
  }, [isRunning])

  const selectedCell = useMemo(
    () =>
      sceneState.scene
        ? findSelectedCell(
            sceneState.scene.cells,
            sceneState.mapper,
            sceneState.dynamicCellStatusById,
            sceneState.selectedCellId,
          )
        : null,
    [sceneState.dynamicCellStatusById, sceneState.mapper, sceneState.scene, sceneState.selectedCellId],
  )

  const cellMatches = useMemo(() => {
    if (!sceneState.scene || !sceneState.mapper) return []
    const query = searchTerm.trim().toLowerCase()
    if (!query) return []
    return flattenCells(sceneState.scene.cells, sceneState.mapper, sceneState.dynamicCellStatusById)
      .filter((cell) => cell.id.toLowerCase().includes(query))
      .slice(0, 8)
  }, [sceneState.dynamicCellStatusById, sceneState.mapper, sceneState.scene, searchTerm])

  if (sceneState.sceneError) {
    return <SceneErrorCard message={sceneState.sceneError} onRetry={sceneState.retryScene} />
  }

  if (!sceneState.scene || !sceneState.mapper) {
    return (
      <div className="relative h-screen bg-background">
        <SceneLoadingOverlay />
      </div>
    )
  }

  return (
    <div className="flex h-screen min-h-0 flex-col bg-background text-slate-900">
      <header className="flex h-16 shrink-0 items-center justify-between border-b border-slate-200 bg-white px-4 shadow-sm">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-primary text-white">
            <Boxes size={20} />
          </div>
          <div>
            <h1 className="text-base font-bold text-slate-950">DTWO Simulation</h1>
            <p className="text-xs text-slate-500">Backend scene model, wave deltas, live warehouse state</p>
          </div>
        </div>
        <div className="hidden items-center gap-2 lg:flex">
          <span className="rounded-full bg-primary-soft px-3 py-1.5 text-xs font-bold text-primary">
            Wave {sceneState.selectedWaveId}
          </span>
          <span className="rounded-full bg-slate-100 px-3 py-1.5 text-xs font-bold text-slate-600">
            Z{sceneState.selectedLevel}.0 {sceneState.showAllLevels ? '+ all levels' : ''}
          </span>
          <span className="inline-flex items-center gap-1.5 rounded-full bg-slate-100 px-3 py-1.5 text-xs font-bold text-slate-600">
            {sceneState.socketStatus === 'open' ? <Wifi size={14} /> : <WifiOff size={14} />}
            {sceneState.socketStatus}
          </span>
          <span className="rounded-full bg-success-soft px-3 py-1.5 text-xs font-bold text-success">
            {isRunning ? 'Running' : 'Paused'} · {formatSeconds(simulationSeconds)}
          </span>
          <button
            type="button"
            onClick={() => setIsRunning((value) => !value)}
            className="inline-flex items-center gap-2 rounded-xl bg-primary px-3 py-2 text-xs font-bold text-white"
          >
            {isRunning ? <Pause size={15} /> : <Play size={15} />}
            {isRunning ? 'Pause' : 'Start'}
          </button>
        </div>
      </header>

      <WarehouseCanvas
        scene={sceneState.scene}
        mapper={sceneState.mapper}
        layers={sceneState.layers}
        selectedLevel={sceneState.selectedLevel}
        showAllLevels={sceneState.showAllLevels}
        selectedCellId={sceneState.selectedCellId}
        dynamicCellStatusById={sceneState.dynamicCellStatusById}
        pickersByOperatorCode={sceneState.pickersByOperatorCode}
        congestionByAisleLabel={sceneState.congestionByAisleLabel}
        isPaused={!isRunning}
        onSelectCell={(cellId) => {
          sceneState.setSelectedCellId(cellId)
          setDrawerOpen(true)
        }}
      >
        {sceneState.sceneLoading ? <SceneLoadingOverlay /> : null}

        <div className="absolute left-4 top-4 z-20 w-[300px] space-y-4 rounded-2xl border border-slate-200 bg-white/95 p-4 shadow-card backdrop-blur">
          <WaveSelector selectedWaveId={sceneState.selectedWaveId} onWaveChange={sceneState.setSelectedWaveId} />
          <LevelSelector
            selectedLevel={sceneState.selectedLevel}
            showAllLevels={sceneState.showAllLevels}
            onLevelChange={(level: WarehouseLevel) => sceneState.setSelectedLevel(level)}
            onShowAllLevelsChange={sceneState.setShowAllLevels}
          />
          <LayerControls layers={sceneState.layers} onChange={sceneState.setLayers} />
          <label className="block space-y-1.5 text-xs font-bold uppercase tracking-wide text-slate-500">
            Search cell
            <input
              value={searchTerm}
              onChange={(event) => setSearchTerm(event.target.value)}
              placeholder="Cell ID"
              className="h-10 w-full rounded-xl border border-slate-200 px-3 text-sm font-semibold normal-case tracking-normal text-slate-800 outline-none focus:border-primary focus:ring-2 focus:ring-primary-soft"
            />
          </label>
          {cellMatches.length > 0 ? (
            <div className="max-h-36 space-y-1 overflow-auto">
              {cellMatches.map((cell) => (
                <button
                  key={cell.id}
                  type="button"
                  onClick={() => {
                    sceneState.setSelectedCellId(cell.id)
                    setDrawerOpen(true)
                  }}
                  className="flex w-full items-center justify-between rounded-xl px-3 py-2 text-left text-xs font-semibold text-slate-700 hover:bg-slate-50"
                >
                  <span>{cell.id}</span>
                  <span className={`rounded-full px-2 py-0.5 ${statusClass(String(cell.status))}`}>{String(cell.status)}</span>
                </button>
              ))}
            </div>
          ) : null}
        </div>

        <div className="absolute bottom-4 left-4 z-20 w-[320px] rounded-2xl border border-slate-200 bg-white/95 p-4 shadow-card backdrop-blur">
          <CongestionLegend />
          <div className="mt-4 h-2 overflow-hidden rounded-full bg-slate-100">
            <div className="h-full w-2/3 rounded-full bg-primary" />
          </div>
          <p className="mt-2 text-xs font-semibold text-slate-500">Wave release progress</p>
        </div>

        <div className="absolute right-4 top-20 z-20 w-[320px] space-y-4">
          <SimulationStatusPanel
            socketStatus={sceneState.socketStatus}
            totalCells={sceneState.metrics.totalCells}
            occupied={sceneState.metrics.occupied}
            empty={sceneState.metrics.empty}
            waveLoading={sceneState.waveLoading}
            waveError={sceneState.waveError}
          />
          <div className="rounded-2xl border border-slate-200 bg-white/95 p-4 shadow-card">
            <div className="mb-3 flex items-center justify-between">
              <p className="text-sm font-bold text-slate-900">Selected Object</p>
              <button
                type="button"
                onClick={() => setDrawerOpen(true)}
                className="text-xs font-bold text-primary"
              >
                Details
              </button>
            </div>
            {selectedCell ? (
              <div className="space-y-2 text-sm">
                <div className="flex items-center justify-between">
                  <span className="font-bold text-slate-900">{selectedCell.id}</span>
                  <span className={`rounded-full px-2 py-0.5 text-xs font-bold ${statusClass(String(selectedCell.status))}`}>
                    {String(selectedCell.status)}
                  </span>
                </div>
                <p className="text-xs text-slate-500">
                  Z{selectedCell.level}.0 · {selectedCell.cell.zone ?? selectedCell.cell.aisle_id ?? 'Backend metadata pending'}
                </p>
              </div>
            ) : (
              <p className="text-sm text-slate-600">Click an item box to inspect its backend cell.</p>
            )}
          </div>
          <div className="rounded-2xl border border-slate-200 bg-white/95 p-4 shadow-card">
            <div className="mb-2 flex items-center gap-2 text-sm font-bold text-slate-900">
              <Activity size={16} className="text-warning" />
              Active alerts
            </div>
            <div className="space-y-2 text-xs font-semibold text-slate-600">
              <p className="rounded-xl bg-warning-soft px-3 py-2 text-warning">Monitor aisle congestion deltas from websocket.</p>
              <p className="rounded-xl bg-slate-50 px-3 py-2">Static scene remains cached while live state changes.</p>
            </div>
          </div>
        </div>

        <SelectedCellDrawer cell={selectedCell} open={drawerOpen} onClose={() => setDrawerOpen(false)} />
      </WarehouseCanvas>
    </div>
  )
}
