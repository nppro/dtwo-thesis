import { useLayoutEffect, useMemo, useRef, type ReactElement } from 'react'
import { ThreeEvent } from '@react-three/fiber'
import * as THREE from 'three'
import type {
  DynamicCellState,
  SceneCellItem,
  WarehouseLevel,
} from '../../types/warehouseScene'
import type { SceneMapper } from '../../utils/sceneUnits'
import { flattenCells } from './sceneRenderUtils'

interface EmptyCellSlotLayerProps {
  readonly cellsByLevel: Readonly<Record<string, readonly SceneCellItem[]>>
  readonly dynamicStatusById: Readonly<Record<string, DynamicCellState>>
  readonly selectedLevel: WarehouseLevel
  readonly showAllLevels: boolean
  readonly mapper: SceneMapper
  readonly onSelectCell: (cellId: string) => void
}

const matrix = new THREE.Matrix4()

export function EmptyCellSlotLayer({
  cellsByLevel,
  dynamicStatusById,
  selectedLevel,
  showAllLevels,
  mapper,
  onSelectCell,
}: EmptyCellSlotLayerProps): ReactElement | null {
  const meshRef = useRef<THREE.InstancedMesh>(null)
  const cells = useMemo(
    () =>
      flattenCells(cellsByLevel, mapper, dynamicStatusById).filter(
        (cell) =>
          String(cell.status).toLowerCase() !== 'occupied' &&
          (showAllLevels || cell.level === selectedLevel),
      ),
    [cellsByLevel, dynamicStatusById, mapper, selectedLevel, showAllLevels],
  )

  useLayoutEffect(() => {
    const mesh = meshRef.current
    if (!mesh) return

    cells.forEach((cell, index) => {
      const levelScale = showAllLevels && cell.level !== selectedLevel ? 0.75 : 1
      matrix.compose(
        new THREE.Vector3(cell.position[0], cell.position[1] + 0.025, cell.position[2]),
        new THREE.Quaternion(),
        new THREE.Vector3(cell.size[0], 0.05 * levelScale, cell.size[2]),
      )
      mesh.setMatrixAt(index, matrix)
    })

    mesh.count = cells.length
    mesh.instanceMatrix.needsUpdate = true
  }, [cells, selectedLevel, showAllLevels])

  if (cells.length === 0) return null

  function handleClick(event: ThreeEvent<MouseEvent>): void {
    event.stopPropagation()
    const instanceId = event.instanceId
    if (typeof instanceId !== 'number') return
    const cell = cells[instanceId]
    if (cell) onSelectCell(cell.id)
  }

  return (
    <instancedMesh ref={meshRef} args={[undefined, undefined, cells.length]} onClick={handleClick}>
      <boxGeometry args={[1, 1, 1]} />
      <meshBasicMaterial color="#DBEAFE" transparent opacity={0.13} depthWrite={false} />
    </instancedMesh>
  )
}
