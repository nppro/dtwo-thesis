import type { ReactElement } from 'react'

export interface ResultColumn<T> {
  key: keyof T
  label: string
  align?: 'left' | 'right'
}

interface ResultTableProps<T extends Record<string, string | number>> {
  columns: readonly ResultColumn<T>[]
  rows: readonly T[]
}

export function ResultTable<T extends Record<string, string | number>>({
  columns,
  rows,
}: ResultTableProps<T>): ReactElement {
  return (
    <div className="overflow-hidden rounded-2xl border border-card-border bg-card">
      <div className="max-h-[420px] overflow-auto">
        <table className="w-full min-w-[680px] border-collapse text-sm">
          <thead className="sticky top-0 z-10 bg-muted-soft text-xs uppercase tracking-wide text-muted">
            <tr>
              {columns.map((column) => (
                <th
                  key={String(column.key)}
                  className={[
                    'border-b border-card-border px-4 py-3 font-semibold',
                    column.align === 'right' ? 'text-right' : 'text-left',
                  ].join(' ')}
                >
                  {column.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, rowIndex) => (
              <tr key={rowIndex} className="transition hover:bg-muted-soft/70">
                {columns.map((column) => (
                  <td
                    key={String(column.key)}
                    className={[
                      'border-b border-card-border px-4 py-3 text-slate-700 last:border-b-0',
                      column.align === 'right'
                        ? 'text-right font-mono tabular-nums'
                        : 'text-left',
                    ].join(' ')}
                  >
                    {row[column.key]}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
