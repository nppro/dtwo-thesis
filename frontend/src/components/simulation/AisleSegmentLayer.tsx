import type { ReactElement } from 'react'
import type { SceneAisleSegment } from '../../types/warehouseScene'
import type { SceneMapper } from '../../utils/sceneUnits'
import { SegmentStrip } from './SegmentStrip'

interface AisleSegmentLayerProps {
  readonly aisleSegments: readonly SceneAisleSegment[]
  readonly mapper: SceneMapper
  readonly congestionByAisleLabel: Readonly<Record<string, number>>
  readonly showCongestion: boolean
}

function congestionStyle(value: number | undefined): { readonly color: string; readonly opacity: number } {
  if (typeof value !== 'number') return { color: '#CBD5E1', opacity: 0.16 }
  if (value >= 0.8) return { color: '#B91C1C', opacity: 0.52 }
  if (value >= 0.55) return { color: '#EF4444', opacity: 0.42 }
  if (value >= 0.3) return { color: '#F59E0B', opacity: 0.34 }
  return { color: '#22C55E', opacity: 0.24 }
}

export function AisleSegmentLayer({
  aisleSegments,
  mapper,
  congestionByAisleLabel,
  showCongestion,
}: AisleSegmentLayerProps): ReactElement | null {
  if (aisleSegments.length === 0) return null

  return (
    <group>
      {aisleSegments.map((segment, index) => {
        const label = segment.label ?? segment.aisle_label ?? `aisle-${index}`
        const style = showCongestion
          ? congestionStyle(congestionByAisleLabel[label])
          : { color: '#DBEAFE', opacity: 0.18 }

        return (
          <SegmentStrip
            key={label}
            from={mapper.cmToWorldPoint({ x: segment.x_start, y: segment.y_start, z: 0 })}
            to={mapper.cmToWorldPoint({ x: segment.x_end, y: segment.y_end, z: 0 })}
            width={2.8}
            color={style.color}
            opacity={style.opacity}
            y={0.028}
          />
        )
      })}
    </group>
  )
}
