import type { ReactElement } from 'react'

interface RQNavigationProps {
  activeRq: string
}

const researchQuestions = ['RQ1', 'RQ2', 'RQ3', 'RQ4', 'RQ5', 'RQ6', 'RQ7']

export function RQNavigation({ activeRq }: RQNavigationProps): ReactElement {
  return (
    <aside className="dtwo-card-pad hidden w-64 shrink-0 xl:block">
      <p className="text-xs font-semibold uppercase tracking-wide text-muted">
        Research Questions
      </p>
      <div className="mt-4 space-y-1">
        {researchQuestions.map((rq) => (
          <button
            type="button"
            key={rq}
            className={[
              'w-full rounded-lg px-3 py-2 text-left text-sm font-medium',
              rq === activeRq
                ? 'bg-primary-soft text-primary'
                : 'text-slate-600 hover:bg-muted-soft',
            ].join(' ')}
          >
            {rq}
          </button>
        ))}
      </div>
    </aside>
  )
}
