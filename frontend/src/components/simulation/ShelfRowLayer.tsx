import { useMemo, type ReactElement } from 'react'
import type { SceneShelfRow, WarehouseLevel } from '../../types/warehouseScene'
import type { SceneMapper } from '../../utils/sceneUnits'
import { isVisibleLevel, levelOpacity, readRowBounds, shelfRowLevel } from './sceneRenderUtils'

interface ShelfRowLayerProps {
  readonly shelfRows: readonly SceneShelfRow[]
  readonly mapper: SceneMapper
  readonly selectedLevel: WarehouseLevel
  readonly showAllLevels: boolean
}

interface RenderRow {
  readonly key: string
  readonly center: readonly [number, number, number]
  readonly width: number
  readonly depth: number
  readonly opacity: number
}

function ShelfRowFrame({ row }: { readonly row: RenderRow }): ReactElement {
  const railY = row.center[1]
  const railThickness = 0.08
  const postThickness = 0.11
  // Posts must span from the floor (y = 0) up to the rail.
  // Previous code used a fixed postHeight=2.2 centred at railY−1.1, which put
  // the post bottom underground on every level (e.g. -2.2 for level 1, -1.0 for
  // level 2). Fix: height = railY, centre = railY / 2, minimum stub 0.10 for the
  // ground-level shelf (railY ≈ 0) so something is visible.
  const postHeight = Math.max(railY, 0.10)
  const postCenterY = railY / 2
  const zFront = row.center[2] - row.depth / 2
  const zBack = row.center[2] + row.depth / 2
  const xLeft = row.center[0] - row.width / 2
  const xRight = row.center[0] + row.width / 2

  return (
    <group>
      <mesh position={[row.center[0], railY, zFront]}>
        <boxGeometry args={[row.width, railThickness, railThickness]} />
        <meshStandardMaterial color="#94A3B8" transparent opacity={row.opacity} roughness={0.8} />
      </mesh>
      <mesh position={[row.center[0], railY, zBack]}>
        <boxGeometry args={[row.width, railThickness, railThickness]} />
        <meshStandardMaterial color="#94A3B8" transparent opacity={row.opacity} roughness={0.8} />
      </mesh>
      <mesh position={[xLeft, railY, row.center[2]]}>
        <boxGeometry args={[railThickness, railThickness, row.depth]} />
        <meshStandardMaterial color="#CBD5E1" transparent opacity={row.opacity} roughness={0.82} />
      </mesh>
      <mesh position={[xRight, railY, row.center[2]]}>
        <boxGeometry args={[railThickness, railThickness, row.depth]} />
        <meshStandardMaterial color="#CBD5E1" transparent opacity={row.opacity} roughness={0.82} />
      </mesh>
      {[
        [xLeft, zFront],
        [xLeft, zBack],
        [xRight, zFront],
        [xRight, zBack],
      ].map(([x, z]) => (
        <mesh key={`${x}-${z}`} position={[x, postCenterY, z]}>
          <boxGeometry args={[postThickness, postHeight, postThickness]} />
          <meshStandardMaterial color="#64748B" transparent opacity={row.opacity} roughness={0.76} />
        </mesh>
      ))}
    </group>
  )
}

export function ShelfRowLayer({
  shelfRows,
  mapper,
  selectedLevel,
  showAllLevels,
}: ShelfRowLayerProps): ReactElement | null {
  const rows = useMemo<RenderRow[]>(
    () =>
      shelfRows
        .filter((row) => isVisibleLevel(shelfRowLevel(row), selectedLevel, showAllLevels))
        .map((row, index) => {
          const bounds = readRowBounds(row)
          const centerCm = {
            x: bounds.xMin + (bounds.xMax - bounds.xMin) / 2,
            y: bounds.yMin + (bounds.yMax - bounds.yMin) / 2,
            z: bounds.heightCm,
          }
          const center = mapper.cmToWorldPoint(centerCm)
          const width = Math.max(mapper.cm(Math.abs(bounds.xMax - bounds.xMin)), 0.5)
          const depth = Math.max(mapper.cm(Math.abs(bounds.yMax - bounds.yMin)), 0.35)
          const rowLevel = shelfRowLevel(row)

          return {
            key: `${row.aisle_id ?? row.aisleId ?? 'row'}-${rowLevel}-${index}`,
            center,
            width,
            depth,
            opacity: 0.35 + levelOpacity(rowLevel, selectedLevel, showAllLevels) * 0.55,
          }
        }),
    [mapper, selectedLevel, shelfRows, showAllLevels],
  )

  if (rows.length === 0) return null

  return (
    <group>
      {rows.map((row) => (
        <ShelfRowFrame key={row.key} row={row} />
      ))}
    </group>
  )
}
