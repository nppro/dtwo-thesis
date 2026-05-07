import type { ReactElement } from 'react'

export function SceneLoadingOverlay(): ReactElement {
  return (
    <div className="absolute inset-0 z-30 flex items-center justify-center bg-white/70 backdrop-blur-sm">
      <div className="rounded-2xl border border-slate-200 bg-white px-5 py-4 text-sm font-bold text-slate-700 shadow-card">
        Loading warehouse scene...
      </div>
    </div>
  )
}
