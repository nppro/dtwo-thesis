import type { ReactElement } from 'react'
import { useSimulationRuns } from '../../../hooks/useSimulationRuns'

interface Props {
  selected: string | null
  onSelect: (uuid: string) => void
}

export function SimRunSelector({ selected, onSelect }: Props): ReactElement {
  const { data: runs, isLoading } = useSimulationRuns()

  return (
    <select
      value={selected ?? ''}
      onChange={e => onSelect(e.target.value)}
      className="rounded-lg border border-card-border bg-card px-3 py-1.5 text-sm text-foreground min-w-[200px] focus:outline-none focus:ring-2 focus:ring-primary/40"
      disabled={isLoading}
    >
      <option value="">— Select simulation run —</option>
      {runs?.map(r => (
        <option key={r.run_uuid} value={r.run_uuid}>
          {r.rq_tag} · {r.condition_label} · rep {r.replication_index}
        </option>
      ))}
    </select>
  )
}
