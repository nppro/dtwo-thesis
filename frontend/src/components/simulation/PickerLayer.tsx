import { Html } from '@react-three/drei'
import type { ReactElement } from 'react'
import type { PickerState } from '../../types/warehouseScene'

interface PickerLayerProps {
  readonly pickersByOperatorCode: Readonly<Record<string, PickerState>>
  readonly labels: boolean
}

function pickerColor(status: string): string {
  if (status === 'picking') return '#F59E0B'
  if (status === 'blocked') return '#EF4444'
  if (status === 'idle') return '#94A3B8'
  return '#2563EB'
}

export function PickerLayer({ pickersByOperatorCode, labels }: PickerLayerProps): ReactElement | null {
  const pickers = Object.values(pickersByOperatorCode)
  if (pickers.length === 0) return null

  return (
    <group>
      {pickers.map((picker) => {
        const color = pickerColor(picker.status)
        return (
          <group key={picker.operatorCode} position={[...picker.position]}>
            <mesh>
              <sphereGeometry args={[0.65, 18, 18]} />
              <meshStandardMaterial color={color} roughness={0.45} />
            </mesh>
            {picker.status === 'blocked' ? (
              <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, -0.45, 0]}>
                <ringGeometry args={[0.85, 1.1, 32]} />
                <meshBasicMaterial color="#EF4444" transparent opacity={0.45} />
              </mesh>
            ) : null}
            {labels ? (
              <Html position={[0, 1.1, 0]} center>
                <div className="rounded-full bg-white/95 px-2 py-0.5 text-[10px] font-semibold text-slate-700 shadow-sm">
                  {picker.operatorCode}
                </div>
              </Html>
            ) : null}
          </group>
        )
      })}
    </group>
  )
}
