import { useEffect, useMemo, useRef, type ReactElement } from 'react'
import { Object3D, type InstancedMesh } from 'three'
import type { ThreeEvent } from '@react-three/fiber'
import type { WarehouseCell } from '../../../types/warehouse'
import type { WarehouseLayers } from './types'

interface RackCellInstancesProps {
  cells: readonly WarehouseCell[]
  layers: WarehouseLayers
  onSelect: (cell: WarehouseCell) => void
  onHoverChange: (cell: WarehouseCell | null) => void
}

interface Transform {
  position: readonly [number, number, number]
  scale: readonly [number, number, number]
}

const emptySlotColor = '#DBEAFE'
const occupiedItemColor = '#10B981'
const reservedColor = '#F59E0B'
const blockedColor = '#EF4444'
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
  opacity = 1,
  basic = false,
  onClick,
  onPointerMove,
  onPointerOut,
}: {
  transforms: readonly Transform[]
  color: string
  opacity?: number
  basic?: boolean
  onClick?: (event: ThreeEvent<MouseEvent>) => void
  onPointerMove?: (event: ThreeEvent<PointerEvent>) => void
  onPointerOut?: () => void
}): ReactElement | null {
  const meshRef = useRef<InstancedMesh>(null)
  const boxArgs = useMemo(() => [1, 1, 1] as const, [])

  useEffect(() => {
    applyMatrices(meshRef.current, transforms)
  }, [transforms])

  if (transforms.length === 0) return null

  return (
    <instancedMesh
      ref={meshRef}
      args={[undefined, undefined, transforms.length]}
      onClick={onClick}
      onPointerMove={onPointerMove}
      onPointerOut={onPointerOut}
      frustumCulled={false}
    >
      <boxGeometry args={boxArgs} />
      {basic ? (
        <meshBasicMaterial color={color} transparent={opacity < 1} opacity={opacity} depthWrite={opacity >= 1} />
      ) : (
        <meshStandardMaterial color={color} transparent={opacity < 1} opacity={opacity} roughness={0.68} depthWrite={opacity >= 1} />
      )}
    </instancedMesh>
  )
}

export function RackCellInstances({
  cells,
  layers,
  onSelect,
  onHoverChange,
}: RackCellInstancesProps): ReactElement | null {
  const visibleCells = cells

  const emptyCells = visibleCells.filter((cell) => cell.status === 'empty')
  const occupiedCells = visibleCells.filter((cell) => cell.status === 'occupied')
  const reservedCells = visibleCells.filter((cell) => cell.status === 'reserved')
  const blockedCells = visibleCells.filter((cell) => cell.status === 'blocked')

  const slotTransforms = useMemo(
    () =>
      emptyCells.map((cell) => ({
        position: [
          cell.position.x,
          cell.position.y - cell.dimensions.height / 2 + 0.04,
          cell.position.z,
        ] as const,
        scale: [cell.dimensions.width * 0.92, 0.045, cell.dimensions.depth * 0.92] as const,
      })),
    [emptyCells],
  )

  const occupiedTransforms = useMemo(
    () =>
      occupiedCells.map((cell) => ({
        position: [
          cell.position.x,
          cell.position.y - cell.dimensions.height / 2 + 0.45,
          cell.position.z,
        ] as const,
        scale: [cell.dimensions.width * 0.68, 0.75, cell.dimensions.depth * 0.68] as const,
      })),
    [occupiedCells],
  )

  const reservedTransforms = useMemo(
    () =>
      reservedCells.map((cell) => ({
        position: [cell.position.x, cell.position.y - cell.dimensions.height / 2 + 0.08, cell.position.z] as const,
        scale: [cell.dimensions.width * 0.98, 0.08, cell.dimensions.depth * 0.98] as const,
      })),
    [reservedCells],
  )

  const blockedTransforms = useMemo(
    () =>
      blockedCells.map((cell) => ({
        position: [cell.position.x, cell.position.y - cell.dimensions.height / 2 + 0.1, cell.position.z] as const,
        scale: [cell.dimensions.width * 1.02, 0.1, cell.dimensions.depth * 1.02] as const,
      })),
    [blockedCells],
  )

  const hitboxTransforms = useMemo(
    () =>
      visibleCells.map((cell) => ({
        position: [cell.position.x, cell.position.y, cell.position.z] as const,
        scale: [cell.dimensions.width * 1.15, cell.dimensions.height * 1.15, cell.dimensions.depth * 1.15] as const,
      })),
    [visibleCells],
  )

  if (visibleCells.length === 0) return null

  function getCellFromEvent(event: ThreeEvent<MouseEvent | PointerEvent>): WarehouseCell | null {
    if (typeof event.instanceId !== 'number') return null
    return visibleCells[event.instanceId] ?? null
  }

  return (
    <group>
      {layers.emptySlots ? (
        <>
          <InstancedBoxes transforms={slotTransforms} color={emptySlotColor} opacity={0.14} basic />
          <InstancedBoxes transforms={reservedTransforms} color={reservedColor} opacity={0.38} basic />
          <InstancedBoxes transforms={blockedTransforms} color={blockedColor} opacity={0.42} basic />
        </>
      ) : null}
      {layers.occupiedItems ? (
        <InstancedBoxes transforms={occupiedTransforms} color={occupiedItemColor} />
      ) : null}
      <InstancedBoxes
        transforms={hitboxTransforms}
        color="#FFFFFF"
        opacity={0}
        basic
        onClick={(event) => {
          event.stopPropagation()
          const cell = getCellFromEvent(event)
          if (cell) onSelect(cell)
        }}
        onPointerMove={(event) => {
          event.stopPropagation()
          onHoverChange(getCellFromEvent(event))
        }}
        onPointerOut={() => onHoverChange(null)}
      />
    </group>
  )
}
