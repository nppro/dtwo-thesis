export type WarehouseCellStatus = 'empty' | 'occupied' | 'reserved' | 'blocked'

export interface WarehouseNode {
  readonly id: string
  readonly node_type: string
  readonly x: number
  readonly y: number
}

export interface WarehouseEdge {
  readonly source: string
  readonly target: string
  readonly weight: number
  readonly edge_type: string
}

export interface WarehouseGraphResponse {
  readonly n_nodes: number
  readonly n_edges: number
  readonly nodes: readonly WarehouseNode[]
  readonly edges: readonly WarehouseEdge[]
}

export interface ShelfCellApi {
  readonly x1: number
  readonly y1: number
  readonly x2: number
  readonly y2: number
}

export interface CellsMeta {
  readonly wh_x_range: readonly [number, number]
  readonly wh_y_range: readonly [number, number]
  readonly level_heights_cm: Readonly<Record<string, number>>
  readonly shelf_height_cm: number
}

export interface NavWaypoint {
  readonly label: string
  readonly x: number
  readonly y: number
  readonly corridor: string
}

export interface WarehouseCellsResponse {
  readonly meta: CellsMeta
  readonly cells: Readonly<Record<string, readonly ShelfCellApi[]>>
  readonly waypoints: readonly NavWaypoint[]
}

export interface WarehouseLevelCellsResponse {
  readonly z_level: number
  readonly n_cells: number
  readonly cells: readonly ShelfCellApi[]
  readonly meta: CellsMeta
  readonly waypoints: readonly NavWaypoint[]
}

export interface WarehouseCellPosition {
  readonly x: number
  readonly y: number
  readonly z: number
}

export interface WarehouseCellDimensions {
  readonly width: number
  readonly depth: number
  readonly height: number
}

export interface WarehouseCell {
  readonly id: string
  readonly zLevel: number
  readonly shelfId?: string
  readonly zone?: string
  readonly itemId?: string
  readonly position: WarehouseCellPosition
  readonly dimensions: WarehouseCellDimensions
  readonly status: WarehouseCellStatus
  readonly occupancy: number
  readonly source: ShelfCellApi
}

export interface AisleHeatmapEntry {
  readonly aisle_label: string
  readonly congestion_index: number
  readonly total_blocks: number
  readonly total_picks: number
}

export interface WarehouseHeatmapResponse {
  readonly run_id: number
  readonly aisles: readonly AisleHeatmapEntry[]
}
