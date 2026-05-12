import type { ReactElement } from 'react'
import type { WebSocketAlert } from '../../../types/warehouse'

type AlertWithId = WebSocketAlert & { id: number }

interface Props { alerts: AlertWithId[] }

export function AlertToasts({ alerts }: Props): ReactElement {
  if (!alerts.length) return <></>

  return (
    <div className="pointer-events-none absolute right-4 top-4 z-50 flex flex-col gap-2">
      {alerts.map(a => (
        <div
          key={a.id}
          className={`rounded-xl border px-4 py-3 text-sm font-medium shadow-lg ${
            a.severity === 'high'
              ? 'border-red-200 bg-red-50 text-red-700'
              : a.severity === 'medium'
                ? 'border-yellow-200 bg-yellow-50 text-yellow-700'
                : 'border-blue-200 bg-blue-50 text-blue-700'
          }`}
        >
          {a.message}
        </div>
      ))}
    </div>
  )
}
