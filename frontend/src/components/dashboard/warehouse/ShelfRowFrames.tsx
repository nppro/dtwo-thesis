import { useEffect, useMemo, useRef, type ReactElement } from 'react'
import { Object3D, type InstancedMesh } from 'three'
import type { NavWaypoint } from '../../../types/warehouse'
import type { ShelfRow, WarehouseSceneBounds } from './types'

interface ShelfRowFramesProps {
  waypoints: readonly NavWaypoint[]
  bounds: WarehouseSceneBounds
  levelYs: Readonly<Record<number, number>>
  scale: number
}

interface Transform {
  position: readonly [number, number, number]
  scale: readonly [number, number, number]
}

const railColor = '#94A3B8'
const postColor = '#CBD5E1'

function applyMatrices(mesh: InstancedMesh | null, transforms: readonly Transform[]): void {
  if (!mesh) return

  const dummy = new Object3D()
  transforms.forEach((transform, index) => {
    dummy.position.set(...transform.position)
    dummy.scale.set(...transform.scale)
    dummy.updateMatrix()
    mesh.setMatrixAt(index, dummy.matrix)
  })
  mesh.instanceMatrix.needsUpdate = true
}

function InstancedBoxes({
  transforms,
  color,
}: {
  transforms: readonly Transform[]
  color: string
}): ReactElement | null {
  const meshRef = useRef<InstancedMesh>(null)
  const boxArgs = useMemo(() => [1, 1, 1] as const, [])

  useEffect(() => {
    applyMatrices(meshRef.current, transforms)
  }, [transforms])

  if (transforms.length === 0) return null

  return (
    <instancedMesh ref={meshRef} args={[undefined, undefined, transforms.length]} frustumCulled={false}>
      <boxGeometry args={boxArgs} />
      <meshBasicMaterial color={color} />
    </instancedMesh>
  )
}

function getWaypointsByPrefix(
  waypoints: readonly NavWaypoint[],
  prefix: 'LC' | 'RC',
): NavWaypoint[] {
  return waypoints
    .filter((waypoint) => waypoint.label.startsWith(`${prefix}-`))
    .sort((a, b) => a.label.localeCompare(b.label, undefined, { numeric: true }))
}

function buildRowsForRange({
  group,
  markers,
  start,
  end,
  x1,
  x2,
  scale,
  bounds,
}: {
  group: ShelfRow['group']
  markers: readonly NavWaypoint[]
  start: number
  end: number
  x1: number
  x2: number
  scale: number
  bounds: WarehouseSceneBounds
}): ShelfRow[] {
  const rows: ShelfRow[] = []

  for (let markerIndex = start; markerIndex < end; markerIndex += 1) {
    const a = markers[markerIndex - 1]
    const b = markers[markerIndex]
    if (!a || !b) continue

    const centerZ = ((a.y + b.y) / 2 - bounds.centerZ) * scale
    const intervalDepth = Math.abs(a.y - b.y) * scale
    const depth = Math.max(intervalDepth * 0.42, 1.8)

    rows.push({
      id: `${group}-${String(markerIndex).padStart(2, '0')}`,
      group,
      x1: (x1 - bounds.centerX) * scale,
      x2: (x2 - bounds.centerX) * scale,
      z1: centerZ - depth / 2,
      z2: centerZ + depth / 2,
    })
  }

  return rows
}

export function buildShelfRowsFromZ1Waypoints(
  waypoints: readonly NavWaypoint[],
  bounds: WarehouseSceneBounds,
  scale: number,
): ShelfRow[] {
  const lc = getWaypointsByPrefix(waypoints, 'LC')
  const rc = getWaypointsByPrefix(waypoints, 'RC')
  const leftX1 = bounds.minX
  const leftX2 = bounds.centerX - bounds.width * 0.13
  const rightX1 = bounds.centerX + bounds.width * 0.13
  const rightX2 = bounds.maxX

  if (lc.length >= 17 && rc.length >= 17) {
    return [
      ...buildRowsForRange({ group: 'LC_TOP', markers: lc, start: 1, end: 8, x1: leftX1, x2: leftX2, scale, bounds }),
      ...buildRowsForRange({ group: 'LC_BOTTOM', markers: lc, start: 8, end: 17, x1: leftX1, x2: leftX2, scale, bounds }),
      ...buildRowsForRange({ group: 'RC', markers: rc, start: 8, end: 17, x1: rightX1, x2: rightX2, scale, bounds }),
    ]
  }

  const fallbackRows: ShelfRow[] = []
  const buildFallback = (group: ShelfRow['group'], count: number, zStart: number, zEnd: number, x1: number, x2: number): void => {
    const step = (zEnd - zStart) / count
    for (let index = 0; index < count; index += 1) {
      fallbackRows.push({
        id: `${group}-${String(index + 1).padStart(2, '0')}`,
        group,
        x1: (x1 - bounds.centerX) * scale,
        x2: (x2 - bounds.centerX) * scale,
        z1: (zStart + step * index - bounds.centerZ) * scale,
        z2: (zStart + step * (index + 0.55) - bounds.centerZ) * scale,
      })
    }
  }

  buildFallback('LC_TOP', 7, bounds.minZ, bounds.minZ + bounds.depth * 0.36, leftX1, leftX2)
  buildFallback('LC_BOTTOM', 9, bounds.minZ + bounds.depth * 0.38, bounds.maxZ, leftX1, leftX2)
  buildFallback('RC', 9, bounds.minZ + bounds.depth * 0.38, bounds.maxZ, rightX1, rightX2)
  return fallbackRows
}

function createShelfFrameTransforms(rows: readonly ShelfRow[], levelYs: Readonly<Record<number, number>>): {
  rails: Transform[]
  posts: Transform[]
} {
  const rails: Transform[] = []
  const posts: Transform[] = []
  const levels = [1, 2, 3, 4]

  rows.forEach((row) => {
    const width = Math.max(row.x2 - row.x1, 1)
    const depth = Math.max(row.z2 - row.z1, 1)
    const centerX = row.x1 + width / 2
    const centerZ = row.z1 + depth / 2

    levels.forEach((level) => {
      const y = levelYs[level] ?? level * 3
      const railY = y + 0.35

      rails.push(
        { position: [centerX, railY, row.z1], scale: [width, 0.1, 0.1] },
        { position: [centerX, railY, row.z2], scale: [width, 0.1, 0.1] },
        { position: [row.x1, railY, centerZ], scale: [0.1, 0.1, depth] },
        { position: [row.x2, railY, centerZ], scale: [0.1, 0.1, depth] },
      )
    })

    const bottomY = Math.min(...levels.map((level) => levelYs[level] ?? level * 3))
    const topY = Math.max(...levels.map((level) => levelYs[level] ?? level * 3)) + 1.1
    const postHeight = topY - bottomY
    const postY = bottomY + postHeight / 2

    posts.push(
      { position: [row.x1, postY, row.z1], scale: [0.16, postHeight, 0.16] },
      { position: [row.x1, postY, row.z2], scale: [0.16, postHeight, 0.16] },
      { position: [row.x2, postY, row.z1], scale: [0.16, postHeight, 0.16] },
      { position: [row.x2, postY, row.z2], scale: [0.16, postHeight, 0.16] },
    )
  })

  return { rails, posts }
}

export function ShelfRowFrames({
  waypoints,
  bounds,
  levelYs,
  scale,
}: ShelfRowFramesProps): ReactElement | null {
  const rows = useMemo(
    () => buildShelfRowsFromZ1Waypoints(waypoints, bounds, scale),
    [bounds, scale, waypoints],
  )
  const transforms = useMemo(
    () => createShelfFrameTransforms(rows, levelYs),
    [levelYs, rows],
  )

  if (rows.length === 0) return null

  return (
    <group>
      <InstancedBoxes transforms={transforms.posts} color={postColor} />
      <InstancedBoxes transforms={transforms.rails} color={railColor} />
    </group>
  )
}

