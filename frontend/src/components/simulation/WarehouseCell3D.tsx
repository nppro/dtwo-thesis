import { Suspense, type ReactElement } from 'react'
import { Canvas } from '@react-three/fiber'
import { Edges } from '@react-three/drei'
import { useQuery } from '@tanstack/react-query'
import { warehouseService } from '../../services/modules/WarehouseService'
import type { WarehouseCell, WarehouseCellStatus } from '../../types/warehouse'

interface WarehouseCellPreviewProps {
  cellId: string
  scale?: number
}

interface WarehouseCell3DProps {
  cell: WarehouseCell
  isActive?: boolean
  onSelect?: (cell: WarehouseCell) => void
  onHoverChange?: (cell: WarehouseCell | null) => void
  scale?: number
}

const rackBodyColor = '#C49A6C'
const rackTopColor = '#E8CFA3'
const rackFrameColor = '#334155'
const rackSideColor = '#8B6F47'

export function WarehouseCell3D({
  cell,
  isActive = false,
  onSelect,
  onHoverChange,
  scale = 0.01,
}: WarehouseCell3DProps): ReactElement {
  const width = cell.dimensions.width * scale
  const height = cell.dimensions.height * scale
  const depth = cell.dimensions.depth * scale

  return (
    <group
      position={[
        cell.position.x * scale,
        cell.position.y * scale,
        cell.position.z * scale,
      ]}
      onClick={(event) => {
        event.stopPropagation()
        onSelect?.(cell)
      }}
      onPointerOver={(event) => {
        event.stopPropagation()
        onHoverChange?.(cell)
      }}
      onPointerOut={() => onHoverChange?.(null)}
    >
      <mesh>
        <boxGeometry args={[width, height, depth]} />
        <meshStandardMaterial color={rackBodyColor} roughness={0.74} metalness={0.02} />
        <Edges color={isActive ? '#2563EB' : rackFrameColor} lineWidth={isActive ? 2.8 : 0.8} />
      </mesh>
      <mesh position={[0, height / 2 + 0.012, 0]}>
        <boxGeometry args={[width * 1.02, 0.035, depth * 1.02]} />
        <meshStandardMaterial color={rackTopColor} roughness={0.58} />
      </mesh>
      <mesh position={[width / 2 + 0.012, 0, 0]}>
        <boxGeometry args={[0.035, height * 1.02, depth * 1.02]} />
        <meshStandardMaterial color={rackSideColor} roughness={0.72} />
      </mesh>
      {isActive ? (
        <mesh>
          <boxGeometry args={[width * 1.18, height * 1.2, depth * 1.18]} />
          <meshBasicMaterial color="#2563EB" transparent opacity={0.16} depthWrite={false} />
        </mesh>
      ) : null}
      <mesh>
        <boxGeometry
          args={[
            width * 1.8,
            height * 1.8,
            depth * 1.8,
          ]}
        />
        <meshBasicMaterial transparent opacity={0} depthWrite={false} />
      </mesh>
    </group>
  )
}

function WarehouseCellScene({
  cellId,
  scale,
}: WarehouseCellPreviewProps & { scale: number }): ReactElement {
  const { data: cell, isLoading, isError } = useQuery({
    queryKey: ['warehouse-cell', cellId],
    queryFn: () => warehouseService.getWarehouseCell(cellId),
  })

  if (isLoading) {
    return (
      <div className="flex h-full items-center justify-center text-sm font-medium text-muted">
        Loading warehouse cell...
      </div>
    )
  }

  if (isError || !cell) {
    return (
      <div className="flex h-full items-center justify-center text-sm font-medium text-danger">
        Unable to load warehouse cell.
      </div>
    )
  }

  return (
    <Canvas camera={{ position: [6, 6, 8], fov: 45 }}>
      <ambientLight intensity={0.55} />
      <directionalLight position={[4, 8, 5]} intensity={1.2} />
      <gridHelper args={[12, 12, '#CBD5E1', '#E2E8F0']} />
      <WarehouseCell3D cell={cell} scale={scale} />
    </Canvas>
  )
}

export default function WarehouseCellPreview3D({
  cellId,
  scale = 0.01,
}: WarehouseCellPreviewProps): ReactElement {
  return (
    <div className="h-[360px] overflow-hidden rounded-2xl border border-card-border bg-card shadow-card">
      <Suspense
        fallback={
          <div className="flex h-full items-center justify-center text-sm font-medium text-muted">
            Loading 3D scene...
          </div>
        }
      >
        <WarehouseCellScene cellId={cellId} scale={scale} />
      </Suspense>
    </div>
  )
}
