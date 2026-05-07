import { useLayoutEffect, useMemo, useRef, type ReactElement } from 'react'
import { ThreeEvent } from '@react-three/fiber'
import * as THREE from 'three'
import type {
  DynamicCellState,
  SceneCellItem,
  WarehouseLevel,
} from '../../types/warehouseScene'
import type { SceneMapper } from '../../utils/sceneUnits'
import { flattenCells, levelOpacity } from './sceneRenderUtils'

interface OccupiedItemLayerProps {
  readonly cellsByLevel: Readonly<Record<string, readonly SceneCellItem[]>>
  readonly dynamicStatusById: Readonly<Record<string, DynamicCellState>>
  readonly selectedLevel: WarehouseLevel
  readonly showAllLevels: boolean
  readonly mapper: SceneMapper
  readonly onSelectCell: (cellId: string) => void
}

const itemColor = new THREE.Color('#10B981')
const dimItemColor = new THREE.Color('#A7F3D0')
const matrix = new THREE.Matrix4()

export function OccupiedItemLayer({
  cellsByLevel,
  dynamicStatusById,
  selectedLevel,
  showAllLevels,
  mapper,
  onSelectCell,
}: OccupiedItemLayerProps): ReactElement | null {
  const meshRef = useRef<THREE.InstancedMesh>(null)
  const cells = useMemo(
    () =>
      flattenCells(cellsByLevel, mapper, dynamicStatusById).filter(
        (cell) =>
          String(cell.status).toLowerCase() === 'occupied' &&
          (showAllLevels || cell.level === selectedLevel),
      ),
    [cellsByLevel, dynamicStatusById, mapper, selectedLevel, showAllLevels],
  )

  useLayoutEffect(() => {
    const mesh = meshRef.current
    if (!mesh) return

    cells.forEach((cell, index) => {
      const opacity = levelOpacity(cell.level, selectedLevel, showAllLevels)
      matrix.compose(
        new THREE.Vector3(cell.position[0], cell.position[1] + cell.size[1] / 2, cell.position[2]),
        new THREE.Quaternion(),
        new THREE.Vector3(cell.size[0] * 0.72, cell.size[1] * 0.82, cell.size[2] * 0.72),
      )
      mesh.setMatrixAt(index, matrix)
      mesh.setColorAt(index, opacity === 1 ? itemColor : dimItemColor)
    })

    mesh.count = cells.length
    mesh.instanceMatrix.needsUpdate = true
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true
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
      <meshStandardMaterial color="#10B981" roughness={0.72} metalness={0.03} />
    </instancedMesh>
  )
}
