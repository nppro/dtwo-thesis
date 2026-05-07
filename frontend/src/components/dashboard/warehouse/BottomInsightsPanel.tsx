import type { ReactElement } from 'react'

function MiniBars({
  values,
  colorClass,
}: {
  values: readonly number[]
  colorClass: string
}): ReactElement {
  return (
    <div className="flex h-24 items-end gap-1.5">
      {values.map((value, index) => (
        <div
          key={`${value}-${index}`}
          className={`flex-1 rounded-t ${colorClass}`}
          style={{ height: `${value}%` }}
        />
      ))}
    </div>
  )
}

export function BottomInsightsPanel(): ReactElement {
  return (
    <section className="grid gap-4 xl:grid-cols-3">
      <article className="dtwo-card-pad">
        <h3 className="text-sm font-semibold text-foreground">Congestion Over Time</h3>
        <MiniBars values={[22, 34, 48, 62, 54, 44, 38, 41, 36, 30]} colorClass="bg-warning" />
      </article>
      <article className="dtwo-card-pad">
        <h3 className="text-sm font-semibold text-foreground">Wave Release Timeline</h3>
        <div className="mt-8 flex items-center gap-2">
          {[1, 2, 3, 4, 5].map((wave) => (
            <div key={wave} className="flex flex-1 flex-col items-center gap-2">
              <div className="h-3 w-full rounded-full bg-primary-soft" />
              <span className="text-xs font-medium text-muted">W{wave}</span>
            </div>
          ))}
        </div>
      </article>
      <article className="dtwo-card-pad">
        <h3 className="text-sm font-semibold text-foreground">Strategy Comparison</h3>
        <MiniBars values={[78, 58, 34]} colorClass="bg-primary" />
        <div className="mt-3 grid grid-cols-3 gap-2 text-center text-xs font-semibold text-muted">
          <span>FCFS</span>
          <span>Seq.</span>
          <span>DTWO</span>
        </div>
      </article>
    </section>
  )
}

