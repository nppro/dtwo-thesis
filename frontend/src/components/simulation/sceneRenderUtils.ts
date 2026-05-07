import type {
  CellSceneStatus,
  DynamicCellState,
  SceneCellItem,
  SceneShelfRow,
  WarehouseLevel,
} from '../../types/warehouseScene'
import type { SceneMapper } from '../../utils/sceneUnits'

export interface RenderCell {
  readonly id: string
  readonly level: WarehouseLevel
  readonly cell: SceneCellItem
  readonly status: CellSceneStatus
  readonly itemId?: string | null
  readonly position: [number, number, number]
  readonly size: [number, number, number]
}

export function getCellId(cell: SceneCellItem, level: string, index: number): string {
  return cell.loc_id ?? cell.id ?? `L${level}-${index}`
}

export function getCellStatus(
  cell: SceneCellItem,
  dynamicStatusById: Readonly<Record<string, DynamicCellState>>,
  id: string,
): CellSceneStatus {
  return dynamicStatusById[id]?.status ?? cell.status ?? 'empty'
}

export function getCellSizeCm(cell: SceneCellItem, level: string): [number, number, number] {
  // Fallback widths match S16 §1.2 averages: level 3/4 ≈ 34.9 cm, level 1/2 ≈ 12.8 cm.
  // Previous values (105 / 35) were ~3× too large and caused oversized boxes for
  // null-loc_id cells (zero-match from the shelf_cells LEFT JOIN).
  const fallbackWidth = level === '3' || level === '4' ? 35 : 13
  return [
    cell.width ?? fallbackWidth,
    cell.height ?? 25,   // _SHELF_HEIGHT_CM from API; constant for all levels
    cell.depth ?? 26,
  ]
}

export function flattenCells(
  cellsByLevel: Readonly<Record<string, readonly SceneCellItem[]>>,
  mapper: SceneMapper,
  dynamicStatusById: Readonly<Record<string, DynamicCellState>>,
): RenderCell[] {
  return Object.entries(cellsByLevel).flatMap(([level, cells]) =>
    cells.map((cell, index) => {
      const id = getCellId(cell, level, index)
      const sizeCm = getCellSizeCm(cell, level)
      const status = getCellStatus(cell, dynamicStatusById, id)
      const itemId = dynamicStatusById[id]?.itemId ?? cell.item_id

      return {
        id,
        level: level as WarehouseLevel,
        cell,
        status,
        itemId,
        position: mapper.cmToWorldPoint({
          x: cell.cx ?? cell.x,
          y: cell.cy ?? cell.y,
          z: cell.cz ?? cell.z,
        }),
        size: mapper.cmToWorldSize({
          width: sizeCm[0],
          height: sizeCm[1],
          depth: sizeCm[2],
        }),
      }
    }),
  )
}

export function isVisibleLevel(
  level: WarehouseLevel | string | number | undefined,
  selectedLevel: WarehouseLevel,
  showAllLevels: boolean,
): boolean {
  return showAllLevels || String(level ?? selectedLevel) === selectedLevel
}

export function levelOpacity(
  level: WarehouseLevel | string | number | undefined,
  selectedLevel: WarehouseLevel,
  showAllLevels: boolean,
): number {
  if (!showAllLevels) return 1
  return String(level ?? selectedLevel) === selectedLevel ? 1 : 0.22
}

export function shelfRowLevel(row: SceneShelfRow): string {
  return String(row.z_level ?? row.zLevel ?? '1')
}

export function readRowBounds(row: SceneShelfRow): {
  readonly xMin: number
  readonly xMax: number
  readonly yMin: number
  readonly yMax: number
  readonly heightCm: number
} {
  return {
    xMin: row.x_min ?? row.min_x ?? 0,
    xMax: row.x_max ?? row.max_x ?? 0,
    yMin: row.y_min ?? row.min_y ?? 0,
    yMax: row.y_max ?? row.max_y ?? 0,
    heightCm: row.height_cm ?? row.heightCm ?? 0,
  }
}
