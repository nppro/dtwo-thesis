import { useMemo, useState, type ReactElement, type ReactNode } from 'react'
import { Canvas } from '@react-three/fiber'
import { Grid, Html, Line, MapControls } from '@react-three/drei'
import type { NavWaypoint, WarehouseCell } from '../../../types/warehouse'
import { CameraModeControls } from './CameraModeControls'
import { HeatmapOverlay } from './HeatmapOverlay'
import { PickerAgent } from './PickerAgent'
import { RackCellInstances } from './RackCellInstances'
import { SelectedCellOutline } from './SelectedCellOutline'
import { ShelfRowFrames } from './ShelfRowFrames'
import { ZoneLabel } from './ZoneLabel'
import type {
  CameraMode,
  PickerAgentState,
  SelectedWarehouseObject,
  WarehouseLayers,
  WarehouseLayoutLevel,
  WarehouseSceneBounds,
} from './types'

interface WarehouseCanvasHeroProps {
  cells: readonly WarehouseCell[]
  waypoints: readonly NavWaypoint[]
  selectedCellId: string | null
  selectedObject: SelectedWarehouseObject
  pickers: readonly PickerAgentState[]
  layers: WarehouseLayers
  layout: WarehouseLayoutLevel
  bounds: WarehouseSceneBounds
  isLoading: boolean
  isRunning: boolean
  children?: ReactNode
  onSelectCell: (cell: WarehouseCell) => void
  onSelectPicker: (picker: PickerAgentState) => void
}

const warehouseScale = 0.105

function LoadingScene(): ReactElement {
  return (
    <div className="flex h-full items-center justify-center bg-slate-50 text-sm font-semibold text-muted">
      Loading warehouse digital twin...
    </div>
  )
}

export function WarehouseCanvasHero({
  cells,
  waypoints,
  selectedCellId,
  selectedObject,
  pickers,
  layers,
  layout,
  bounds,
  isLoading,
  isRunning,
  children,
  onSelectCell,
  onSelectPicker,
}: WarehouseCanvasHeroProps): ReactElement {
  const [cameraMode, setCameraMode] = useState<CameraMode>('3d')
  const [resetKey, setResetKey] = useState(0)
  const [hoveredCell, setHoveredCell] = useState<WarehouseCell | null>(null)

  const centeredCells = useMemo(
    () => {
      return cells.map((cell) => ({
        ...cell,
        position: {
          x: (cell.position.x - bounds.centerX) * warehouseScale,
          y: cell.position.y * warehouseScale,
          z: (cell.position.z - bounds.centerZ) * warehouseScale,
        },
        dimensions: {
          width: Math.max(cell.dimensions.width * warehouseScale, 0.24),
          depth: Math.max(cell.dimensions.depth * warehouseScale, 0.24),
          height: Math.max(cell.dimensions.height * warehouseScale, 0.72),
        },
      }))
    },
    [bounds.centerX, bounds.centerZ, cells],
  )

  const selectedVisualCell = useMemo(
    () => centeredCells.find((cell) => cell.id === selectedCellId) ?? null,
    [centeredCells, selectedCellId],
  )
  const selectedLevel = Number(layout.slice(1, 2))
  const selectedLevelY =
    selectedVisualCell?.position.y ?? centeredCells.find((cell) => cell.zLevel === selectedLevel)?.position.y ?? 0.1
  const levelYs = useMemo(() => {
    const entries = [1, 2, 3, 4].map((level) => {
      const levelCells = centeredCells.filter((cell) => cell.zLevel === level)
      const y =
        levelCells.length > 0
          ? levelCells.reduce((sum, cell) => sum + cell.position.y, 0) / levelCells.length
          : level * 3
      return [level, y] as const
    })
    return Object.fromEntries(entries) as Readonly<Record<number, number>>
  }, [centeredCells])

  const cameraPosition =
    cameraMode === 'top'
      ? [0, 145, 0.01] as const
      : cameraMode === 'follow'
        ? [-35, 58, 68] as const
        : [90, 95, 105] as const

  return (
    <section className="relative h-[calc(100vh-64px)] min-h-[680px] overflow-hidden bg-slate-50">
      {isLoading ? (
        <LoadingScene />
      ) : (
        <Canvas
          key={`${cameraMode}-${resetKey}`}
          camera={{ position: cameraPosition, fov: 38 }}
          dpr={[1, 1.5]}
          frameloop={isRunning ? 'always' : 'demand'}
        >
          <color attach="background" args={['#F8FAFC']} />
          <ambientLight intensity={0.85} />
          <hemisphereLight args={['#FFFFFF', '#64748B', 0.65]} />
          <directionalLight position={[60, 90, 50]} intensity={1.25} />
          <mesh position={[0, -0.015, 0]} rotation={[-Math.PI / 2, 0, 0]}>
            <planeGeometry args={[120, 180]} />
            <meshStandardMaterial color="#F1F5F9" />
          </mesh>
          <Grid
            position={[0, 0.005, 0]}
            args={[120, 180]}
            cellSize={5}
            cellThickness={0.45}
            cellColor="#CBD5E1"
            sectionSize={20}
            sectionThickness={0.9}
            sectionColor="#94A3B8"
            fadeDistance={180}
            fadeStrength={0.45}
            infiniteGrid={false}
          />
          <MapControls
            makeDefault
            target={[0, 0, 0]}
            enableRotate
            enableZoom
            enableDamping
            dampingFactor={0.08}
            enablePan
            screenSpacePanning
            minPolarAngle={0.2}
            maxPolarAngle={Math.PI / 2.2}
            maxDistance={220}
            minDistance={45}
          />

          <mesh position={[0, 0.02, 12]} rotation={[-Math.PI / 2, 0, 0]}>
            <planeGeometry args={[16, 82]} />
            <meshStandardMaterial color="#DBEAFE" transparent opacity={0.45} depthWrite={false} />
          </mesh>
          <mesh position={[36, 0.025, 62]} rotation={[-Math.PI / 2, 0, 0]}>
            <planeGeometry args={[24, 18]} />
            <meshStandardMaterial color="#DCFCE7" transparent opacity={0.5} depthWrite={false} />
          </mesh>

          {layers.heatmap ? (
            <>
              <HeatmapOverlay position={[-36, 0.05, -42]} size={[34, 30]} level="low" />
              <HeatmapOverlay position={[0, 0.06, 12]} size={[16, 78]} level="veryHigh" />
              <HeatmapOverlay position={[38, 0.055, -28]} size={[30, 36]} level="medium" />
              <HeatmapOverlay position={[36, 0.06, 62]} size={[24, 18]} level="high" />
            </>
          ) : null}

          {layers.highlightSelectedLevel ? (
            <mesh position={[0, selectedLevelY - 0.2, 0]} rotation={[-Math.PI / 2, 0, 0]}>
              <planeGeometry args={[116, 174]} />
              <meshBasicMaterial color="#2563EB" transparent opacity={0.045} depthWrite={false} />
            </mesh>
          ) : null}

          {layers.zoneLabels ? (
            <>
                <ZoneLabel label="Zone A" position={[-40, 0.12, -62]} />
                <ZoneLabel label="Zone B" position={[-42, 0.12, 58]} />
                <ZoneLabel label="Zone C" position={[42, 0.12, -60]} />
                <ZoneLabel label="Zone D — Main Corridor" position={[0, 0.12, 12]} />
                <ZoneLabel label="Zone E — Staging / Packing" position={[36, 0.12, 74]} />
            </>
          ) : null}

          {layers.rackFrames ? (
            <ShelfRowFrames
              waypoints={waypoints}
              bounds={bounds}
              levelYs={levelYs}
              scale={warehouseScale}
            />
          ) : null}

          {layers.emptySlots || layers.occupiedItems
            ? (
                <>
                  <RackCellInstances
                    cells={centeredCells}
                    layers={layers}
                    onSelect={onSelectCell}
                    onHoverChange={setHoveredCell}
                  />
                  <SelectedCellOutline cell={selectedVisualCell} />
                  {layers.cellIds && selectedVisualCell ? (
                    <Html
                      position={[
                        selectedVisualCell.position.x,
                        selectedVisualCell.position.y + selectedVisualCell.dimensions.height / 2 + 1.1,
                        selectedVisualCell.position.z,
                      ]}
                      center
                      distanceFactor={42}
                    >
                      <span className="rounded-full border border-primary/20 bg-card/95 px-2 py-1 font-mono text-[10px] font-bold text-primary shadow-card">
                        {selectedVisualCell.id}
                      </span>
                    </Html>
                  ) : null}
                </>
              )
            : null}

          {layers.navigationGraph ? (
            <>
              <Line points={[[-58, 0.12, 0], [58, 0.12, 0]]} color="#06B6D4" lineWidth={1.6} transparent opacity={0.55} />
              <Line points={[[0, 0.12, -74], [0, 0.12, 78]]} color="#06B6D4" lineWidth={1.6} transparent opacity={0.55} />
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
                  lineWidth={2.2}
                  transparent
                  opacity={0.78}
                />
              ))
            : null}
        </Canvas>
      )}

      {hoveredCell ? (
        <div className="pointer-events-none absolute left-[292px] top-4 z-20 rounded-xl border border-card-border bg-card/95 px-3 py-2 text-xs shadow-card">
          <p className="font-mono font-bold text-foreground">{hoveredCell.id}</p>
          <p className="mt-1 capitalize text-muted">{hoveredCell.status}</p>
        </div>
      ) : null}

      <CameraModeControls
        cameraMode={cameraMode}
        onCameraModeChange={setCameraMode}
        onReset={() => setResetKey((key) => key + 1)}
      />
      {children}
    </section>
  )
}
