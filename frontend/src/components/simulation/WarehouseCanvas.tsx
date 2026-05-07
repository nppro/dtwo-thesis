import { Canvas } from '@react-three/fiber'
import { RotateCcw, Square, View } from 'lucide-react'
import { Suspense, useState, type ReactElement, type ReactNode } from 'react'
import type {
  DynamicCellState,
  PickerState,
  SceneLayers,
  WarehouseLevel,
  WarehouseSceneResponse,
} from '../../types/warehouseScene'
import type { SceneMapper } from '../../utils/sceneUnits'
import { CameraMode } from './WarehouseCameraControls'
import { WarehouseScene } from './WarehouseScene'

interface WarehouseCanvasProps {
  readonly scene: WarehouseSceneResponse
  readonly mapper: SceneMapper
  readonly layers: SceneLayers
  readonly selectedLevel: WarehouseLevel
  readonly showAllLevels: boolean
  readonly selectedCellId: string | null
  readonly dynamicCellStatusById: Readonly<Record<string, DynamicCellState>>
  readonly pickersByOperatorCode: Readonly<Record<string, PickerState>>
  readonly congestionByAisleLabel: Readonly<Record<string, number>>
  readonly isPaused: boolean
  readonly onSelectCell: (cellId: string) => void
  readonly children?: ReactNode
}

export function WarehouseCanvas({
  scene,
  mapper,
  layers,
  selectedLevel,
  showAllLevels,
  selectedCellId,
  dynamicCellStatusById,
  pickersByOperatorCode,
  congestionByAisleLabel,
  isPaused,
  onSelectCell,
  children,
}: WarehouseCanvasProps): ReactElement {
  const [cameraMode, setCameraMode] = useState<CameraMode>('3d')
  const [cameraResetVersion, setCameraResetVersion] = useState(0)

  return (
    <div className="relative min-h-0 flex-1 overflow-hidden bg-background">
      <Canvas
        dpr={[1, 1.5]}
        frameloop={isPaused ? 'demand' : 'always'}
        // near: 1.0 / far: 5000 match the API SceneCamera contract and prevent
        // z-fighting between the floor plane (y=-0.02) and the grid (y=0.01).
        // The initial position is overridden immediately by WarehouseCameraControls.
        camera={{ position: [90, 95, 105], fov: scene.camera?.fov ?? 45, near: 1, far: 5000 }}
        className="h-full w-full"
      >
        <Suspense fallback={null}>
          <WarehouseScene
            scene={scene}
            mapper={mapper}
            layers={layers}
            selectedLevel={selectedLevel}
            showAllLevels={showAllLevels}
            selectedCellId={selectedCellId}
            dynamicCellStatusById={dynamicCellStatusById}
            pickersByOperatorCode={pickersByOperatorCode}
            congestionByAisleLabel={congestionByAisleLabel}
            cameraMode={cameraMode}
            cameraResetVersion={cameraResetVersion}
            onSelectCell={onSelectCell}
          />
        </Suspense>
      </Canvas>

      <div className="absolute right-4 top-4 z-20 flex rounded-2xl border border-slate-200 bg-white/95 p-1 shadow-card">
        <button
          type="button"
          onClick={() => setCameraMode('3d')}
          className={`inline-flex items-center gap-2 rounded-xl px-3 py-2 text-xs font-bold ${
            cameraMode === '3d' ? 'bg-primary text-white' : 'text-slate-600 hover:bg-slate-100'
          }`}
        >
          <View size={15} />
          3D View
        </button>
        <button
          type="button"
          onClick={() => setCameraMode('top')}
          className={`inline-flex items-center gap-2 rounded-xl px-3 py-2 text-xs font-bold ${
            cameraMode === 'top' ? 'bg-primary text-white' : 'text-slate-600 hover:bg-slate-100'
          }`}
        >
          <Square size={15} />
          Top View
        </button>
        <button
          type="button"
          onClick={() => setCameraResetVersion((value) => value + 1)}
          className="inline-flex items-center gap-2 rounded-xl px-3 py-2 text-xs font-bold text-slate-600 hover:bg-slate-100"
        >
          <RotateCcw size={15} />
          Reset
        </button>
      </div>

      {children}
    </div>
  )
}
