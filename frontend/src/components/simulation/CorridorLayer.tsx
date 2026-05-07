import { Html } from '@react-three/drei'
import type { ReactElement } from 'react'
import type { SceneCorridor } from '../../types/warehouseScene'
import type { SceneMapper } from '../../utils/sceneUnits'
import { SegmentStrip } from './SegmentStrip'

interface CorridorLayerProps {
  readonly corridors: readonly SceneCorridor[]
  readonly mapper: SceneMapper
  readonly labels: boolean
}

export function CorridorLayer({ corridors, mapper, labels }: CorridorLayerProps): ReactElement | null {
  if (corridors.length === 0) return null

  return (
    <group>
      {corridors.flatMap((corridor, corridorIndex) => {
        const waypoints = corridor.waypoints ?? []
        const corridorId = corridor.corridor_id ?? corridor.id ?? corridor.label ?? `corridor-${corridorIndex}`
        const isMain = corridorId.toUpperCase().includes('CC')
        const points = waypoints.map((point) => mapper.cmToWorldPoint({ x: point.x, y: point.y, z: 0 }))
        const labelPoint = points[Math.floor(points.length / 2)]

        return [
          ...points.slice(0, -1).map((point, index) => (
            <SegmentStrip
              key={`${corridorId}-${index}`}
              from={point}
              to={points[index + 1]}
              width={isMain ? 5.2 : 3.5}
              color={isMain ? '#BFDBFE' : '#E0F2FE'}
              opacity={isMain ? 0.3 : 0.22}
              y={0.018}
            />
          )),
          labels && labelPoint ? (
            <Html key={`${corridorId}-label`} position={[labelPoint[0], 0.08, labelPoint[2]]} center>
              <div className="rounded-full border border-slate-200 bg-white/90 px-2.5 py-1 text-[11px] font-semibold text-slate-600 shadow-sm">
                {corridor.label ?? corridorId}
              </div>
            </Html>
          ) : null,
        ]
      })}
    </group>
  )
}
