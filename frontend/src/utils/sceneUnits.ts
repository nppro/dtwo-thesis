import type { SceneBounds } from '../types/warehouseScene'

export const CM_TO_WORLD = 0.04

// Authoritative level → height-above-floor mapping (cm), mirrors _LEVEL_HEIGHTS in the API.
// Used as fallback when cz is absent so objects don't collapse to floor level.
const LEVEL_HEIGHT_CM: Readonly<Record<string, number>> = {
  '1': 0,
  '2': 30,
  '3': 60,
  '4': 90,
}

type PointLike =
  | readonly number[]
  | {
      readonly x?: number
      readonly y?: number
      readonly z?: number
      readonly cx?: number
      readonly cy?: number
      readonly cz?: number
      readonly height?: number
      readonly z_level?: number | string
    }

type SizeLike =
  | readonly number[]
  | {
      readonly width?: number
      readonly w?: number
      readonly height?: number
      readonly h?: number
      readonly depth?: number
      readonly d?: number
    }

function readNumber(value: unknown, fallback = 0): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : fallback
}

function readBound(bounds: SceneBounds, keys: readonly (keyof SceneBounds)[], fallback = 0): number {
  for (const key of keys) {
    const value = bounds[key]
    if (typeof value === 'number' && Number.isFinite(value)) return value
  }

  return fallback
}

function isNumberTuple(value: PointLike | SizeLike): value is readonly number[] {
  return Array.isArray(value)
}

export interface SceneMapper {
  readonly centerCmX: number
  readonly centerCmY: number
  readonly cmToWorldPoint: (point: PointLike) => [number, number, number]
  readonly cmToWorldSize: (size: SizeLike) => [number, number, number]
  readonly cm: (value: number) => number
}

export function createSceneMapper(bounds: SceneBounds): SceneMapper {
  const minX = readBound(bounds, ['min_x', 'x_min', 'minX'])
  const maxX = readBound(bounds, ['max_x', 'x_max', 'maxX'])
  const minY = readBound(bounds, ['min_y', 'y_min', 'minY'])
  const maxY = readBound(bounds, ['max_y', 'y_max', 'maxY'])

  const centerCmX = readNumber(bounds.center_x, (minX + maxX) / 2)
  const centerCmY = readNumber(bounds.center_y, (minY + maxY) / 2)

  return {
    centerCmX,
    centerCmY,
    cmToWorldPoint(point) {
      if (isNumberTuple(point)) {
        const x = readNumber(point[0])
        const y = readNumber(point[1])
        const z = readNumber(point[2])
        return [(x - centerCmX) * CM_TO_WORLD, z * CM_TO_WORLD, (y - centerCmY) * CM_TO_WORLD]
      }

      const x = readNumber(point.x ?? point.cx)
      const y = readNumber(point.y ?? point.cy)
      // z_level fallback: look up the actual height-in-cm (0/30/60/90), NOT the
      // raw level number (1/2/3/4) which would place everything at near-floor.
      const zLevelCm =
        point.z_level !== undefined
          ? (LEVEL_HEIGHT_CM[String(point.z_level)] ?? 0)
          : 0
      const z = readNumber(point.z ?? point.cz ?? point.height, zLevelCm)

      return [(x - centerCmX) * CM_TO_WORLD, z * CM_TO_WORLD, (y - centerCmY) * CM_TO_WORLD]
    },
    cmToWorldSize(size) {
      if (isNumberTuple(size)) {
        const width = readNumber(size[0], 1)
        const height = readNumber(size[1], 1)
        const depth = readNumber(size[2], 1)
        return [width * CM_TO_WORLD, height * CM_TO_WORLD, depth * CM_TO_WORLD]
      }

      const width = readNumber(size.width ?? size.w, 1)
      const height = readNumber(size.height ?? size.h, 1)
      const depth = readNumber(size.depth ?? size.d, 1)

      return [width * CM_TO_WORLD, height * CM_TO_WORLD, depth * CM_TO_WORLD]
    },
    cm(value) {
      return value * CM_TO_WORLD
    },
  }
}
