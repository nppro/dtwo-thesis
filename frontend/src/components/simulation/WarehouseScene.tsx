import { Grid } from '@react-three/drei'
import { useMemo, type ReactElement } from 'react'
import type {
  DynamicCellState,
  PickerState,
  SceneLayers,
  WarehouseLevel,
  WarehouseSceneResponse,
} from '../../types/warehouseScene'
import type { SceneMapper } from '../../utils/sceneUnits'
import { AisleSegmentLayer } from './AisleSegmentLayer'
import { CameraMode, WarehouseCameraControls } from './WarehouseCameraControls'
import { CorridorLayer } from './CorridorLayer'
import { EmptyCellSlotLayer } from './EmptyCellSlotLayer'
import { OccupiedItemLayer } from './OccupiedItemLayer'
import { PickerLayer } from './PickerLayer'
import { SelectedCellOutline } from './SelectedCellOutline'
import { ShelfRowLayer } from './ShelfRowLayer'

interface WarehouseSceneProps {
  readonly scene: WarehouseSceneResponse
  readonly mapper: SceneMapper
  readonly layers: SceneLayers
  readonly selectedLevel: WarehouseLevel
  readonly showAllLevels: boolean
  readonly selectedCellId: string | null
  readonly dynamicCellStatusById: Readonly<Record<string, DynamicCellState>>
  readonly pickersByOperatorCode: Readonly<Record<string, PickerState>>
  readonly congestionByAisleLabel: Readonly<Record<string, number>>
  readonly cameraMode: CameraMode
  readonly cameraResetVersion: number
  readonly onSelectCell: (cellId: string) => void
}

export function WarehouseScene({
  scene,
  mapper,
  layers,
  selectedLevel,
  showAllLevels,
  selectedCellId,
  dynamicCellStatusById,
  pickersByOperatorCode,
  congestionByAisleLabel,
  cameraMode,
  cameraResetVersion,
  onSelectCell,
}: WarehouseSceneProps): ReactElement {
  const floorSize = useMemo(() => {
    const minX = scene.bounds.min_x ?? scene.bounds.x_min ?? scene.bounds.minX ?? 0
    const maxX = scene.bounds.max_x ?? scene.bounds.x_max ?? scene.bounds.maxX ?? 1
    const minY = scene.bounds.min_y ?? scene.bounds.y_min ?? scene.bounds.minY ?? 0
    const maxY = scene.bounds.max_y ?? scene.bounds.y_max ?? scene.bounds.maxY ?? 1
    return [Math.max(mapper.cm(Math.abs(maxX - minX)) + 18, 40), Math.max(mapper.cm(Math.abs(maxY - minY)) + 18, 40)]
  }, [mapper, scene.bounds])

  return (
    <>
      <color attach="background" args={['#F8FAFC']} />
      <ambientLight intensity={0.85} />
      <hemisphereLight args={['#FFFFFF', '#CBD5E1', 0.75]} />
      <directionalLight position={[60, 90, 50]} intensity={1.25} />

      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, -0.02, 0]}>
        <planeGeometry args={[floorSize[0], floorSize[1]]} />
        <meshBasicMaterial color="#F1F5F9" />
      </mesh>
      <Grid
        position={[0, 0.01, 0]}
        args={[floorSize[0], floorSize[1]]}
        cellSize={2}
        sectionSize={10}
        cellColor="#CBD5E1"
        sectionColor="#94A3B8"
        fadeDistance={180}
        fadeStrength={1}
        infiniteGrid={false}
      />

      {layers.aisleSegments ? (
        <AisleSegmentLayer
          aisleSegments={scene.aisle_segments ?? []}
          mapper={mapper}
          congestionByAisleLabel={congestionByAisleLabel}
          showCongestion={layers.congestion}
        />
      ) : null}

      {layers.corridors ? (
        <CorridorLayer corridors={scene.corridors ?? []} mapper={mapper} labels={layers.labels} />
      ) : null}

      {layers.shelfRows ? (
        <ShelfRowLayer
          shelfRows={scene.shelf_rows}
          mapper={mapper}
          selectedLevel={selectedLevel}
          showAllLevels={showAllLevels}
        />
      ) : null}

      {layers.emptyCells ? (
        <EmptyCellSlotLayer
          cellsByLevel={scene.cells}
          dynamicStatusById={dynamicCellStatusById}
          selectedLevel={selectedLevel}
          showAllLevels={showAllLevels}
          mapper={mapper}
          onSelectCell={onSelectCell}
        />
      ) : null}

      {layers.occupiedItems ? (
        <OccupiedItemLayer
          cellsByLevel={scene.cells}
          dynamicStatusById={dynamicCellStatusById}
          selectedLevel={selectedLevel}
          showAllLevels={showAllLevels}
          mapper={mapper}
          onSelectCell={onSelectCell}
        />
      ) : null}

      <SelectedCellOutline
        selectedCellId={selectedCellId}
        cellsByLevel={scene.cells}
        dynamicStatusById={dynamicCellStatusById}
        mapper={mapper}
        selectedLevel={selectedLevel}
        showAllLevels={showAllLevels}
      />

      {layers.pickers ? <PickerLayer pickersByOperatorCode={pickersByOperatorCode} labels={layers.labels} /> : null}

      <WarehouseCameraControls
        camera={scene.camera}
        mapper={mapper}
        mode={cameraMode}
        resetVersion={cameraResetVersion}
      />
    </>
  )
}
