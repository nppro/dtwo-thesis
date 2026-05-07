import { Edges } from '@react-three/drei'
import { useMemo, type ReactElement } from 'react'
import type {
  DynamicCellState,
  SceneCellItem,
  WarehouseLevel,
} from '../../types/warehouseScene'
import type { SceneMapper } from '../../utils/sceneUnits'
import { getCellId, getCellSizeCm } from './sceneRenderUtils'

interface SelectedCellOutlineProps {
  readonly selectedCellId: string | null
  readonly cellsByLevel: Readonly<Record<string, readonly SceneCellItem[]>>
  readonly dynamicStatusById: Readonly<Record<string, DynamicCellState>>
  readonly mapper: SceneMapper
  readonly selectedLevel: WarehouseLevel
  readonly showAllLevels: boolean
}

export function SelectedCellOutline({
  selectedCellId,
  cellsByLevel,
  dynamicStatusById: _dynamicStatusById,  // not needed for position/size
  mapper,
  selectedLevel,
  showAllLevels,
}: SelectedCellOutlineProps): ReactElement | null {
  // Only cell geometry (position + size) is needed for the outline — not the
  // dynamic status. Removing dynamicStatusById from the dependency array prevents
  // a full flattenCells pass (~9,168 cells) on every WebSocket cell_update message.
  const selectedCell = useMemo(() => {
    if (!selectedCellId) return null
    for (const [level, cells] of Object.entries(cellsByLevel)) {
      for (let i = 0; i < cells.length; i++) {
        const cell = cells[i]
        if (!cell) continue
        const id = getCellId(cell, level, i)
        if (id !== selectedCellId) continue
        const sizeCm = getCellSizeCm(cell, level)
        return {
          id,
          level: level as WarehouseLevel,
          position: mapper.cmToWorldPoint({ x: cell.cx ?? cell.x, y: cell.cy ?? cell.y, z: cell.cz ?? cell.z }),
          size: mapper.cmToWorldSize({ width: sizeCm[0], height: sizeCm[1], depth: sizeCm[2] }),
        }
      }
    }
    return null
  }, [cellsByLevel, mapper, selectedCellId])  // dynamicStatusById intentionally omitted

  if (!selectedCell || (!showAllLevels && selectedCell.level !== selectedLevel)) return null

  return (
    <group position={selectedCell.position}>
      <mesh position={[0, selectedCell.size[1] / 2 + 0.08, 0]}>
        <boxGeometry args={[selectedCell.size[0] * 1.18, selectedCell.size[1] * 1.24, selectedCell.size[2] * 1.18]} />
        <meshBasicMaterial color="#2563EB" transparent opacity={0.08} depthWrite={false} />
        <Edges color="#2563EB" scale={1.02} />
      </mesh>
    </group>
  )
}
