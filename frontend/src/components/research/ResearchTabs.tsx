import type { ReactElement } from 'react'

const tabs = [
  'Overview',
  'Experiment Setup',
  'Results',
  'Statistical Test',
  'Discussion',
] as const

export function ResearchTabs(): ReactElement {
  return (
    <div className="border-b border-card-border">
      <div className="flex gap-6 overflow-x-auto">
        {tabs.map((tab, index) => (
          <button
            type="button"
            key={tab}
            className={[
              'whitespace-nowrap border-b-2 px-1 pb-3 text-sm font-semibold',
              index === 0
                ? 'border-primary text-primary'
                : 'border-transparent text-muted hover:text-foreground',
            ].join(' ')}
          >
            {tab}
          </button>
        ))}
      </div>
    </div>
  )
}
