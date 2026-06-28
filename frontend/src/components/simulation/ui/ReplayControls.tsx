import { type ReactElement } from 'react'
import { Pause, Play } from 'lucide-react'
import type { CongestionViewMode } from '../../../types/warehouse'

interface ReplayControlsProps {
  mode:         CongestionViewMode
  onModeChange: (mode: CongestionViewMode) => void
  /** Current replay sim time (s) */
  t:            number
  /** Total run duration (s) — 0 until the first snapshot arrives */
  duration:     number
  playing:      boolean
  onSeek:       (t: number) => void
  onPlayToggle: () => void
  /** True when no run is selected */
  disabled:     boolean
}

const MODES: Array<{ key: CongestionViewMode; label: string }> = [
  { key: 'live',      label: 'Live'      },
  { key: 'replay',    label: 'Replay'    },
  { key: 'aggregate', label: 'Aggregate' },
]

function formatSimTime(seconds: number): string {
  const m = Math.floor(seconds / 60)
  const s = Math.floor(seconds % 60)
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

/**
 * Congestion view-mode switch + replay scrubber.
 *
 * Live      — WS stream / 500 ms poll (existing behaviour)
 * Replay    — scrub/play through the run's CongestionLog time series
 * Aggregate — whole-run congestion footprint painted once
 */
export function ReplayControls({
  mode,
  onModeChange,
  t,
  duration,
  playing,
  onSeek,
  onPlayToggle,
  disabled,
}: ReplayControlsProps): ReactElement {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <div className="flex overflow-hidden rounded-lg border border-card-border">
        {MODES.map(({ key, label }) => (
          <button
            key={key}
            type="button"
            disabled={disabled}
            onClick={() => onModeChange(key)}
            className={`px-2.5 py-1 text-xs font-medium transition disabled:cursor-not-allowed disabled:opacity-50 ${
              mode === key
                ? 'bg-primary text-white'
                : 'bg-white text-muted hover:bg-slate-50'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {mode === 'replay' && (
        <>
          <button
            type="button"
            disabled={disabled || duration <= 0}
            onClick={onPlayToggle}
            title={duration <= 0 ? 'No congestion data recorded for this run' : undefined}
            aria-label={playing ? 'Pause replay' : 'Play replay'}
            className="inline-flex h-7 w-7 items-center justify-center rounded-full border border-primary/40 bg-primary/10 text-primary transition hover:bg-primary/20 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {playing ? <Pause size={13} /> : <Play size={13} />}
          </button>
          <input
            type="range"
            min={0}
            max={Math.max(duration, 1)}
            step={1}
            value={Math.min(t, duration)}
            disabled={disabled || duration <= 0}
            onChange={e => onSeek(Number(e.target.value))}
            aria-label="Replay sim time"
            className="h-1 w-36 cursor-pointer accent-primary disabled:cursor-not-allowed"
          />
          <span className="font-mono text-xs text-muted">
            {duration > 0
              ? `${formatSimTime(t)} / ${formatSimTime(duration)}`
              : 'no replay data'}
          </span>
        </>
      )}
    </div>
  )
}
