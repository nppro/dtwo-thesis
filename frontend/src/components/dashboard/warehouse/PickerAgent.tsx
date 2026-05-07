import type { ReactElement } from 'react'
import { Html } from '@react-three/drei'
import type { PickerAgentState } from './types'

const pickerColor: Record<PickerAgentState['status'], string> = {
  moving: '#2563EB',
  picking: '#F59E0B',
  blocked: '#EF4444',
  idle: '#94A3B8',
}

interface PickerAgentProps {
  picker: PickerAgentState
  isActive: boolean
  onSelect: (picker: PickerAgentState) => void
}

export function PickerAgent({
  picker,
  isActive,
  onSelect,
}: PickerAgentProps): ReactElement {
  return (
    <group position={picker.position}>
      <mesh
        onClick={(event) => {
          event.stopPropagation()
          onSelect(picker)
        }}
      >
        <sphereGeometry args={[isActive ? 2.1 : 1.65, 24, 24]} />
        <meshStandardMaterial
          color={pickerColor[picker.status]}
          emissive={isActive ? '#1E3A8A' : '#000000'}
          emissiveIntensity={isActive ? 0.25 : 0}
          roughness={0.45}
        />
      </mesh>
      <mesh position={[0, -1.7, 0]}>
        <cylinderGeometry args={[1.05, 1.25, 1.8, 18]} />
        <meshStandardMaterial color={pickerColor[picker.status]} roughness={0.5} />
      </mesh>
      <Html position={[0, 3.7, 0]} center distanceFactor={36}>
        <span className="rounded-full border border-card-border bg-card/95 px-2 py-0.5 font-mono text-[10px] font-semibold text-slate-700 shadow-card">
          {picker.id}
        </span>
      </Html>
    </group>
  )
}
