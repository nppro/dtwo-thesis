import type { ReactElement } from 'react'
import { Edges } from '@react-three/drei'
import type { WarehouseCell } from '../../../types/warehouse'

interface SelectedCellOutlineProps {
  cell: WarehouseCell | null
}

export function SelectedCellOutline({ cell }: SelectedCellOutlineProps): ReactElement | null {
  if (!cell) return null

  const { width, height, depth } = cell.dimensions
  const slotY = -height / 2 + 0.08

  return (
    <group position={[cell.position.x, cell.position.y, cell.position.z]}>
      <mesh position={[0, slotY, 0]}>
        <boxGeometry args={[width * 1.16, 0.16, depth * 1.16]} />
        <meshBasicMaterial color="#2563EB" transparent opacity={0.22} depthWrite={false} />
        <Edges color="#2563EB" lineWidth={3} />
      </mesh>
      {cell.status === 'occupied' ? (
        <mesh position={[0, slotY + 0.45, 0]}>
          <boxGeometry args={[width * 0.8, 0.9, depth * 0.8]} />
          <meshBasicMaterial color="#2563EB" transparent opacity={0.18} depthWrite={false} />
          <Edges color="#2563EB" lineWidth={2.4} />
        </mesh>
      ) : null}
    </group>
  )
}
