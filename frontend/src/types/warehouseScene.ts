export type WarehouseLevel = '1' | '2' | '3' | '4'

export type CellSceneStatus = 'empty' | 'occupied' | 'reserved' | 'blocked' | string

export interface SceneBounds {
  readonly min_x?: number
  readonly max_x?: number
  readonly min_y?: number
  readonly max_y?: number
  readonly x_min?: number
  readonly x_max?: number
  readonly y_min?: number
  readonly y_max?: number
  readonly minX?: number
  readonly maxX?: number
  readonly minY?: number
  readonly maxY?: number
  readonly center_x?: number
  readonly center_y?: number
}

export interface SceneCamera {
  readonly position?: readonly [number, number, number]
  readonly target?: readonly [number, number, number]
  readonly fov?: number
  readonly near?: number
  readonly far?: number
}

export interface SceneShelfRow {
  readonly aisle_id?: string
  readonly aisleId?: string
  readonly zone?: string
  readonly z_level?: number | string
  readonly zLevel?: number | string
  readonly x_min?: number
  readonly x_max?: number
  readonly y_min?: number
  readonly y_max?: number
  readonly min_x?: number
  readonly max_x?: number
  readonly min_y?: number
  readonly max_y?: number
  readonly height_cm?: number
  readonly heightCm?: number
  readonly n_locations?: number
}

export interface SceneCellItem {
  readonly loc_id?: string
  readonly id?: string
  readonly cx?: number
  readonly cy?: number
  readonly cz?: number
  readonly x?: number
  readonly y?: number
  readonly z?: number
  readonly z_level?: number | string
  readonly width?: number
  readonly depth?: number
  readonly height?: number
  readonly status?: CellSceneStatus
  readonly item_id?: string | null
  readonly shelf_id?: string
  readonly shelf_row?: string
  readonly aisle_id?: string
  readonly zone?: string
}

export interface SceneCorridorWaypoint {
  readonly label?: string
  readonly x?: number
  readonly y?: number
}

export interface SceneCorridor {
  readonly corridor_id?: string
  readonly id?: string
  readonly label?: string
  readonly x_approx?: number
  readonly waypoints?: readonly SceneCorridorWaypoint[]
}

export interface SceneAisleSegment {
  readonly label?: string
  readonly aisle_label?: string
  readonly x_start?: number
  readonly y_start?: number
  readonly x_end?: number
  readonly y_end?: number
  readonly capacity?: number
}

export interface WarehouseSceneResponse {
  readonly bounds: SceneBounds
  readonly camera?: SceneCamera
  readonly shelf_rows: readonly SceneShelfRow[]
  readonly cells: Readonly<Record<string, readonly SceneCellItem[]>>
  readonly corridors?: readonly SceneCorridor[]
  readonly aisle_segments?: readonly SceneAisleSegment[]
}

export interface CellStatusItem {
  readonly loc_id?: string
  readonly cell_id?: string
  readonly id?: string
  readonly x?: number
  readonly y?: number
  readonly z_level?: number | string
  readonly status?: CellSceneStatus
  readonly item_id?: string | null
  readonly occupied?: boolean
}

export interface WaveStatusResponse {
  readonly wave_id: number
  readonly total_cells: number
  readonly occupied: number
  readonly empty: number
  readonly cells: readonly CellStatusItem[]
}

export interface DynamicCellState {
  readonly status: CellSceneStatus
  readonly itemId?: string | null
  readonly occupied?: boolean
}

export interface PickerState {
  readonly operatorCode: string
  readonly status: 'moving' | 'picking' | 'blocked' | 'idle' | string
  readonly position: readonly [number, number, number]
  readonly raw: {
    readonly x?: number
    readonly y?: number
    readonly z_level?: number | string
  }
}

export interface SceneLayers {
  readonly shelfRows: boolean
  readonly emptyCells: boolean
  readonly occupiedItems: boolean
  readonly corridors: boolean
  readonly aisleSegments: boolean
  readonly pickers: boolean
  readonly congestion: boolean
  readonly labels: boolean
}

export type SocketStatus = 'idle' | 'connecting' | 'open' | 'closed' | 'error' | 'reconnecting'
