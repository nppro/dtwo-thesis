import { useMemo, useState, type ReactElement } from 'react'
import { Canvas } from '@react-three/fiber'
import { Line, OrbitControls } from '@react-three/drei'
import type { WarehouseCell } from '../../../types/warehouse'
import { WarehouseCell3D } from '../../simulation/WarehouseCell3D'
import { CongestionLegend } from '../../simulation/CongestionLegend'
import { HeatmapOverlay } from './HeatmapOverlay'
import { PickerAgent } from './PickerAgent'
import { ZoneLabel } from './ZoneLabel'
import type {
  CameraMode,
  PickerAgentState,
  SelectedWarehouseObject,
  WarehouseLayers,
  WarehouseSceneBounds,
} from './types'

interface WarehouseCanvasCardProps {
  cells: readonly WarehouseCell[]
  selectedCellId: string | null
  selectedObject: SelectedWarehouseObject
  pickers: readonly PickerAgentState[]
  layers: WarehouseLayers
  bounds: WarehouseSceneBounds
  isLoading: boolean
  onSelectCell: (cell: WarehouseCell) => void
  onSelectPicker: (picker: PickerAgentState) => void
}

const scale = 0.022

function LoadingCanvas(): ReactElement {
  return (
    <div className="flex h-[720px] items-center justify-center bg-slate-50 text-sm font-semibold text-muted">
      Loading warehouse digital twin...
    </div>
  )
}

export function WarehouseCanvasCard({
  cells,
  selectedCellId,
  selectedObject,
  pickers,
  layers,
  bounds,
  isLoading,
  onSelectCell,
  onSelectPicker,
}: WarehouseCanvasCardProps): ReactElement {
  const [cameraMode, setCameraMode] = useState<CameraMode>('3d')
  const [resetKey, setResetKey] = useState(0)
  const [hoveredCell, setHoveredCell] = useState<WarehouseCell | null>(null)

  const centeredCells = useMemo(
    () =>
      cells.map((cell) => ({
        ...cell,
        position: {
          x: (cell.position.x - bounds.centerX) * scale,
          y: cell.position.y * scale,
          z: (cell.position.z - bounds.centerZ) * scale,
        },
        dimensions: {
          width: Math.max(cell.dimensions.width * scale, 0.1),
          depth: Math.max(cell.dimensions.depth * scale, 0.1),
          height: Math.max(cell.dimensions.height * scale, 0.16),
        },
      })),
    [bounds.centerX, bounds.centerZ, cells],
  )

  return (
    <section className="dtwo-card min-h-[720px] overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-card-border px-5 py-4">
        <div>
          <h2 className="text-base font-semibold text-foreground">3D Warehouse Operations View</h2>
          <p className="text-sm text-muted">Racks are neutral; congestion, pickers, and routes carry operational color.</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <CongestionLegend />
          <button
            type="button"
            onClick={() => setResetKey((key) => key + 1)}
            className="rounded-lg border border-card-border bg-card px-3 py-2 text-xs font-semibold text-slate-700"
          >
            Reset camera
          </button>
          <button
            type="button"
            onClick={() => setCameraMode(cameraMode === '3d' ? 'top' : '3d')}
            className="rounded-lg bg-primary px-3 py-2 text-xs font-semibold text-white"
          >
            {cameraMode === '3d' ? 'Top view' : '3D view'}
          </button>
        </div>
      </div>

      {isLoading ? (
        <LoadingCanvas />
      ) : (
        <div className="relative h-[720px] bg-slate-50">
          <Canvas
            key={`${cameraMode}-${resetKey}`}
            camera={{
              position: cameraMode === 'top' ? [0, 24, 0.01] : [0, 11, 16],
              fov: cameraMode === 'top' ? 42 : 48,
            }}
          >
            <ambientLight intensity={0.72} />
            <pointLight position={[0, 8, 8]} intensity={1.2} />
            <gridHelper args={[24, 24, '#CBD5E1', '#E2E8F0']} />
            <OrbitControls makeDefault target={[0, 0, 0]} enableDamping dampingFactor={0.08} />

            {layers.heatmap ? (
              <>
                <HeatmapOverlay position={[-4.4, 0.015, -4.8]} size={[5.4, 4.2]} level="low" />
                <HeatmapOverlay position={[-0.1, 0.02, 1.5]} size={[4.8, 7.8]} level="high" />
                <HeatmapOverlay position={[4.6, 0.018, -2.2]} size={[4.2, 5.2]} level="medium" />
                <HeatmapOverlay position={[5.0, 0.018, 5.2]} size={[3.2, 2.8]} level="medium" />
              </>
            ) : null}

            {layers.zoneLabels ? (
              <>
                <ZoneLabel label="Zone A — Upper-left Storage" position={[-4.6, 0.06, -6.3]} />
                <ZoneLabel label="Zone B — Lower-left Storage" position={[-4.7, 0.06, 5.5]} />
                <ZoneLabel label="Zone C — Upper-right Storage" position={[4.7, 0.06, -5.8]} />
                <ZoneLabel label="Zone D — Main Corridor" position={[0, 0.06, 1.3]} />
                <ZoneLabel label="Zone E — Staging / Packing" position={[5.2, 0.06, 6.4]} />
              </>
            ) : null}

          {layers.rackFrames || layers.emptySlots || layers.occupiedItems
              ? centeredCells.map((cell) => (
                  <WarehouseCell3D
                    key={cell.id}
                    cell={cell}
                    scale={1}
                    isActive={cell.id === selectedCellId}
                    onSelect={onSelectCell}
                    onHoverChange={setHoveredCell}
                  />
                ))
              : null}

            {layers.navigationGraph ? (
              <>
                <Line points={[[-7, 0.05, 0], [7, 0.05, 0]]} color="#06B6D4" lineWidth={1.5} transparent opacity={0.5} />
                <Line points={[[0, 0.05, -7], [0, 0.05, 7]]} color="#06B6D4" lineWidth={1.5} transparent opacity={0.5} />
              </>
            ) : null}

            {pickers.map((picker) => (
              <PickerAgent
                key={picker.id}
                picker={picker}
                isActive={selectedObject?.type === 'picker' && selectedObject.item.id === picker.id}
                onSelect={onSelectPicker}
              />
            ))}

            {layers.pickerRoutes
              ? pickers.map((picker) => (
                  <Line
                    key={`${picker.id}-route`}
                    points={picker.route}
                    color={picker.status === 'blocked' ? '#EF4444' : '#2563EB'}
                    lineWidth={2}
                    transparent
                    opacity={0.7}
                  />
                ))
              : null}
          </Canvas>

          {hoveredCell ? (
            <div className="pointer-events-none absolute left-5 top-5 rounded-xl border border-card-border bg-card/95 px-3 py-2 text-xs shadow-card">
              <p className="font-mono font-bold text-foreground">{hoveredCell.id}</p>
              <p className="mt-1 capitalize text-muted">{hoveredCell.status}</p>
            </div>
          ) : null}
        </div>
      )}
    </section>
  )
}
