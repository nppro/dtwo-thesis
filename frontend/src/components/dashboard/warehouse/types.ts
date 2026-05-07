import type { WarehouseCell } from '../../../types/warehouse'

export type WarehouseStrategy = 'FCFS' | 'Sequential' | 'DTWO Joint'
export type WarehouseLayoutLevel = 'Z1.0' | 'Z2.0' | 'Z3.0' | 'Z4.0'
export type SimulationSpeed = '1x' | '2x' | '5x'
export type CameraMode = '3d' | 'top' | 'follow'

export interface WarehouseLayers {
  rackFrames: boolean
  emptySlots: boolean
  occupiedItems: boolean
  cellIds: boolean
  showAllLevels: boolean
  highlightSelectedLevel: boolean
  heatmap: boolean
  pickerRoutes: boolean
  zoneLabels: boolean
  navigationGraph: boolean
  skuDensity: boolean
}

export interface PickerAgentState {
  id: string
  status: 'moving' | 'picking' | 'blocked' | 'idle'
  position: readonly [number, number, number]
  route: readonly [number, number, number][]
  delayMinutes: number
  nextTarget: string
}

export type SelectedWarehouseObject =
  | { type: 'cell'; item: WarehouseCell }
  | { type: 'picker'; item: PickerAgentState }
  | null

export interface WarehouseSceneBounds {
  minX: number
  maxX: number
  minZ: number
  maxZ: number
  centerX: number
  centerZ: number
  width: number
  depth: number
}

export interface ShelfRow {
  id: string
  group: 'LC_TOP' | 'LC_BOTTOM' | 'RC'
  x1: number
  x2: number
  z1: number
  z2: number
}
