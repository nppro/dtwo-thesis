import type { ReactElement } from 'react'
import { CheckCircle2 } from 'lucide-react'

interface FindingCardProps {
  title: string
  findings: readonly string[]
  tone?: 'blue' | 'green'
}

export function FindingCard({
  title,
  findings,
  tone = 'blue',
}: FindingCardProps): ReactElement {
  const toneClass =
    tone === 'green'
      ? 'border-l-success bg-success-soft/30'
      : 'border-l-primary bg-primary-soft/40'

  return (
    <article className={`dtwo-card border-l-4 p-5 ${toneClass}`}>
      <h3 className="text-base font-semibold text-foreground">{title}</h3>
      <ul className="mt-4 space-y-2">
        {findings.map((finding) => (
          <li key={finding} className="flex gap-2 text-sm leading-6 text-slate-700">
            <CheckCircle2 size={16} className="mt-1 shrink-0 text-success" />
            <span>{finding}</span>
          </li>
        ))}
      </ul>
    </article>
  )
}
