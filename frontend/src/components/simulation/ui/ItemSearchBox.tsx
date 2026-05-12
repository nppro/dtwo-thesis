import { useState, type ReactElement, type RefObject } from 'react'
import { Search } from 'lucide-react'
import { warehouseApi } from '../../../services/modules/WarehouseApiService'
import type { SceneManager } from '../scene/SceneManager'
import type { StorageLocationResult } from '../../../types/warehouse'

interface Props {
  sceneManagerRef: RefObject<SceneManager | null>
}

export function ItemSearchBox({ sceneManagerRef }: Props): ReactElement {
  const [query,   setQuery]   = useState('')
  const [results, setResults] = useState<StorageLocationResult[]>([])
  const [loading, setLoading] = useState(false)

  async function handleChange(q: string): Promise<void> {
    setQuery(q)
    if (q.length < 2) { setResults([]); return }
    setLoading(true)
    try {
      const res = await warehouseApi.searchStorageLocations(q)
      setResults(res.slice(0, 10))
    } finally {
      setLoading(false)
    }
  }

  async function select(loc: StorageLocationResult): Promise<void> {
    setResults([])
    setQuery(loc.label)
    await sceneManagerRef.current?.highlightCell(
      loc.label,
      loc.rack_id,
      loc.x_cm,
      loc.y_cm,
      loc.z_level * 100
    )
  }

  return (
    <div className="w-52 rounded-xl border border-white/10 bg-black/70 px-3 py-2 backdrop-blur">
      <div className="flex items-center gap-2">
        <Search size={13} className="text-white/50" />
        <input
          value={query}
          onChange={e => void handleChange(e.target.value)}
          placeholder="Search location…"
          className="w-full bg-transparent text-xs text-white placeholder-white/40 outline-none"
        />
        {loading && <span className="text-white/40">…</span>}
      </div>
      {results.length > 0 && (
        <div className="mt-2 space-y-1">
          {results.map(r => (
            <button
              key={r.label}
              onClick={() => void select(r)}
              className="block w-full rounded px-2 py-1 text-left text-xs text-white/80 hover:bg-white/10"
            >
              <span className="font-mono">{r.label}</span>
              <span className="ml-2 text-white/40">z={r.z_level} {r.zone}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
