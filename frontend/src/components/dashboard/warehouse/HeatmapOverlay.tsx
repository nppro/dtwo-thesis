import type { ReactElement } from 'react'

interface HeatmapOverlayProps {
  position: readonly [number, number, number]
  size: readonly [number, number]
  level: 'low' | 'medium' | 'high' | 'veryHigh'
}

const heatmapColor: Record<HeatmapOverlayProps['level'], string> = {
  low: '#22C55E',
  medium: '#F59E0B',
  high: '#EF4444',
  veryHigh: '#B91C1C',
}

const heatmapOpacity: Record<HeatmapOverlayProps['level'], number> = {
  low: 0.25,
  medium: 0.35,
  high: 0.45,
  veryHigh: 0.55,
}

export function HeatmapOverlay({
  position,
  size,
  level,
}: HeatmapOverlayProps): ReactElement {
  return (
    <mesh position={position} rotation={[-Math.PI / 2, 0, 0]}>
      <planeGeometry args={size} />
      <meshStandardMaterial
        color={heatmapColor[level]}
        transparent
        opacity={heatmapOpacity[level]}
        depthWrite={false}
      />
    </mesh>
  )
}
