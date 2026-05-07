import type { ReactElement } from 'react'

interface WaveSelectorProps {
  readonly selectedWaveId: number
  readonly onWaveChange: (waveId: number) => void
}

export function WaveSelector({ selectedWaveId, onWaveChange }: WaveSelectorProps): ReactElement {
  return (
    <label className="space-y-1.5 text-xs font-bold uppercase tracking-wide text-slate-500">
      Wave
      <input
        type="number"
        min={1}
        value={selectedWaveId}
        onChange={(event) => onWaveChange(Number(event.target.value) || 1)}
        className="h-10 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm font-semibold normal-case tracking-normal text-slate-800 outline-none transition focus:border-primary focus:ring-2 focus:ring-primary-soft"
      />
    </label>
  )
}
