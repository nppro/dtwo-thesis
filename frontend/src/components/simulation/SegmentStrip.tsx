import type { ReactElement } from 'react'
import * as THREE from 'three'

interface SegmentStripProps {
  readonly from: readonly [number, number, number]
  readonly to: readonly [number, number, number]
  readonly width: number
  readonly color: string
  readonly opacity: number
  readonly y?: number
}

export function SegmentStrip({
  from,
  to,
  width,
  color,
  opacity,
  y = 0.015,
}: SegmentStripProps): ReactElement | null {
  const start = new THREE.Vector3(from[0], y, from[2])
  const end = new THREE.Vector3(to[0], y, to[2])
  const midpoint = start.clone().add(end).multiplyScalar(0.5)
  const delta = end.clone().sub(start)
  const length = delta.length()

  if (length <= 0.001) return null

  const angle = Math.atan2(delta.x, delta.z)

  return (
    <mesh position={[midpoint.x, y, midpoint.z]} rotation={[-Math.PI / 2, 0, -angle]}>
      <planeGeometry args={[width, length]} />
      <meshBasicMaterial color={color} transparent opacity={opacity} depthWrite={false} />
    </mesh>
  )
}
