import type { ReactElement } from 'react'
import { Text } from '@react-three/drei'

interface ZoneLabelProps {
  label: string
  position: readonly [number, number, number]
}

export function ZoneLabel({ label, position }: ZoneLabelProps): ReactElement {
  return (
    <Text
      position={position}
      rotation={[-Math.PI / 2, 0, 0]}
      fontSize={0.34}
      color="#1E3A8A"
      anchorX="center"
      anchorY="middle"
    >
      {label}
    </Text>
  )
}

