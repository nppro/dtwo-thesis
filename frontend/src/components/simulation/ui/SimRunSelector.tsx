import { useMemo, useState, type ReactElement } from 'react'
import { Database } from 'lucide-react'
import { useSimulationRuns } from '../../../hooks/useSimulationRuns'
import type { SimulationRun } from '../../../types/warehouse'

interface Props {
  selected: string | null
  onSelect: (uuid: string) => void
}

export function SimRunSelector({ selected, onSelect }: Props): ReactElement {
  const [showAll, setShowAll] = useState(false)

  // By default only show runs that have replay data — avoids empty/failed runs
  const { data: runs, isLoading } = useSimulationRuns({ hasData: !showAll, status: 'completed' })

  const groups = useMemo(() => {
    const m = new Map<string, SimulationRun[]>()
    for (const r of runs ?? []) {
      const key = r.condition_label || 'other'
      const list = m.get(key)
      if (list) list.push(r)
      else m.set(key, [r])
    }
    return [...m.entries()]
  }, [runs])

  const selectedRun = runs?.find(r => r.run_uuid === selected)

  return (
    <div className="flex items-center gap-2">
      <div className="relative">
        <select
          value={selected ?? ''}
          onChange={e => onSelect(e.target.value)}
          className="rounded-lg border border-card-border bg-card pl-3 pr-8 py-1.5 text-sm text-foreground min-w-[240px] focus:outline-none focus:ring-2 focus:ring-primary/40"
          disabled={isLoading}
        >
          <option value="">
            {isLoading ? 'Loading runs…' : '— Select simulation run —'}
          </option>
          {groups.map(([condition, conditionRuns]) => (
            <optgroup key={condition} label={condition}>
              {conditionRuns.map(r => (
                <option key={r.run_uuid} value={r.run_uuid}>
                  {r.rq_tag} · rep {r.replication_index}
                  {r.has_congestion_data ? ` · ${r.congestion_log_count} logs` : ' · no data'}
                  {' · '}{r.run_uuid.slice(0, 8)}
                </option>
              ))}
            </optgroup>
          ))}
        </select>
      </div>

      {/* Data-availability badge for selected run */}
      {selectedRun && (
        <div
          title={`${selectedRun.congestion_log_count} congestion logs · ${selectedRun.route_waypoint_count} route waypoints`}
          className={`flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ${
            selectedRun.has_congestion_data
              ? 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200'
              : 'bg-amber-50 text-amber-700 ring-1 ring-amber-200'
          }`}
        >
          <Database size={10} />
          {selectedRun.has_congestion_data
            ? `${selectedRun.congestion_log_count} logs`
            : 'no data'}
        </div>
      )}

      {/* Toggle: replay-ready only vs all runs */}
      <button
        type="button"
        onClick={() => setShowAll(v => !v)}
        className="text-[11px] text-muted hover:text-foreground underline-offset-2 hover:underline"
        title={showAll ? 'Show only runs with replay data' : 'Show all runs including empty ones'}
      >
        {showAll ? 'replay-ready only' : 'show all'}
      </button>
    </div>
  )
}
