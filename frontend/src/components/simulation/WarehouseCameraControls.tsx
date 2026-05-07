import { MapControls } from '@react-three/drei'
import { useThree } from '@react-three/fiber'
import { useEffect, useRef, type ReactElement } from 'react'
import * as THREE from 'three'
import type { SceneCamera } from '../../types/warehouseScene'
import type { SceneMapper } from '../../utils/sceneUnits'

export type CameraMode = '3d' | 'top'

interface WarehouseCameraControlsProps {
  readonly camera?: SceneCamera
  readonly mapper: SceneMapper
  readonly mode: CameraMode
  readonly resetVersion: number
}

function cameraPosition(camera: SceneCamera | undefined, mapper: SceneMapper, mode: CameraMode): [number, number, number] {
  if (mode === 'top') return [0, 180, 0.01]
  if (camera?.position) return cameraTupleToWorld(camera.position, mapper)
  return [90, 95, 105]
}

function cameraTarget(camera: SceneCamera | undefined, mapper: SceneMapper): [number, number, number] {
  if (camera?.target) return cameraTupleToWorld(camera.target, mapper)
  return [0, 0, 0]
}

function cameraTupleToWorld(tuple: readonly [number, number, number], mapper: SceneMapper): [number, number, number] {
  return [
    (tuple[0] - mapper.centerCmX) * mapper.cm(1),
    tuple[1] * mapper.cm(1),
    (tuple[2] - mapper.centerCmY) * mapper.cm(1),
  ]
}

export function WarehouseCameraControls({
  camera,
  mapper,
  mode,
  resetVersion,
}: WarehouseCameraControlsProps): ReactElement {
  const controlsRef = useRef<React.ElementRef<typeof MapControls>>(null)
  const { camera: threeCamera, invalidate } = useThree()

  useEffect(() => {
    const position = cameraPosition(camera, mapper, mode)
    const target = cameraTarget(camera, mapper)

    threeCamera.position.set(...position)
    threeCamera.lookAt(new THREE.Vector3(...target))
    controlsRef.current?.target.set(...target)
    controlsRef.current?.update()
    invalidate()
  }, [camera, invalidate, mapper, mode, resetVersion, threeCamera])

  return (
    <MapControls
      ref={controlsRef}
      enableDamping
      dampingFactor={0.08}
      enableRotate
      enablePan
      enableZoom
      screenSpacePanning
      minPolarAngle={0.2}
      maxPolarAngle={Math.PI / 2.2}
      minDistance={40}
      maxDistance={220}
      mouseButtons={{
        LEFT: THREE.MOUSE.ROTATE,
        MIDDLE: THREE.MOUSE.DOLLY,
        RIGHT: THREE.MOUSE.PAN,
      }}
      touches={{
        ONE: THREE.TOUCH.PAN,
        TWO: THREE.TOUCH.DOLLY_ROTATE,
      }}
    />
  )
}
