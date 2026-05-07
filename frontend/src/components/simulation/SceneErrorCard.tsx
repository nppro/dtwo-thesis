import { AlertCircle, RefreshCcw } from 'lucide-react'
import type { ReactElement } from 'react'

interface SceneErrorCardProps {
  readonly message: string
  readonly onRetry: () => void
}

export function SceneErrorCard({ message, onRetry }: SceneErrorCardProps): ReactElement {
  return (
    <div className="flex h-full min-h-[520px] items-center justify-center bg-background p-6">
      <div className="max-w-md rounded-2xl border border-danger/20 bg-white p-6 text-center shadow-card">
        <AlertCircle className="mx-auto mb-3 text-danger" size={30} />
        <h2 className="text-lg font-bold text-slate-900">Warehouse scene unavailable</h2>
        <p className="mt-2 text-sm text-slate-600">{message}</p>
        <button
          type="button"
          onClick={onRetry}
          className="mt-5 inline-flex items-center gap-2 rounded-xl bg-primary px-4 py-2 text-sm font-bold text-white shadow-sm"
        >
          <RefreshCcw size={16} />
          Retry
        </button>
      </div>
    </div>
  )
}
