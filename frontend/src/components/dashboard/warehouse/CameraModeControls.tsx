import type { ReactElement } from 'react'
import type { CameraMode } from './types'

interface CameraModeControlsProps {
  cameraMode: CameraMode
  onCameraModeChange: (mode: CameraMode) => void
  onReset: () => void
}

export function CameraModeControls({
  cameraMode,
  onCameraModeChange,
  onReset,
}: CameraModeControlsProps): ReactElement {
  return (
    <div className="absolute left-1/2 top-4 z-20 flex -translate-x-1/2 gap-2 rounded-2xl border border-card-border bg-card/95 p-2 shadow-card backdrop-blur">
      {(['3d', 'top', 'follow'] as const).map((mode) => (
        <button
          key={mode}
          type="button"
          onClick={() => onCameraModeChange(mode)}
          className={[
            'rounded-lg px-3 py-2 text-xs font-semibold capitalize',
            cameraMode === mode ? 'bg-primary text-white' : 'text-slate-600 hover:bg-muted-soft',
          ].join(' ')}
        >
          {mode === '3d' ? '3D View' : mode === 'top' ? 'Top View' : 'Follow Picker'}
        </button>
      ))}
      <button type="button" onClick={onReset} className="rounded-lg border border-card-border px-3 py-2 text-xs font-semibold text-slate-700">
        Reset
      </button>
    </div>
  )
}

