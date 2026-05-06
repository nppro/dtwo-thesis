import type { ReactElement } from 'react'
import { Download, ExternalLink, Image } from 'lucide-react'

interface ResearchFigureCardProps {
  title: string
  rq: string
  caption: string
  figureName: string
  imageSrc?: string
}

export function ResearchFigureCard({
  title,
  rq,
  caption,
  figureName,
  imageSrc,
}: ResearchFigureCardProps): ReactElement {
  return (
    <article className="dtwo-card overflow-hidden">
      <div className="flex items-center justify-between border-b border-card-border px-5 py-4">
        <div>
          <div className="flex items-center gap-2">
            <span className="rounded-full bg-primary-soft px-2 py-1 text-xs font-semibold text-primary">
              {rq}
            </span>
            <h3 className="text-sm font-semibold text-foreground">{title}</h3>
          </div>
          <p className="mt-1 text-xs text-muted">{figureName}</p>
        </div>
      </div>
      <div className="m-5 flex min-h-56 items-center justify-center rounded-xl border border-dashed border-card-border bg-muted-soft">
        {imageSrc ? (
          <img src={imageSrc} alt={title} className="max-h-80 object-contain" />
        ) : (
          <div className="flex flex-col items-center gap-2 text-muted">
            <Image size={32} />
            <span className="text-sm font-medium">{figureName}</span>
          </div>
        )}
      </div>
      <div className="border-t border-card-border px-5 py-4">
        <p className="text-sm leading-6 text-slate-600">{caption}</p>
        <div className="mt-4 flex flex-wrap gap-2">
          <button className="inline-flex items-center gap-2 rounded-full border border-card-border px-3 py-2 text-xs font-semibold text-slate-700">
            <ExternalLink size={14} />
            View PDF
          </button>
          <button className="inline-flex items-center gap-2 rounded-full border border-card-border px-3 py-2 text-xs font-semibold text-slate-700">
            <Download size={14} />
            Download CSV
          </button>
        </div>
      </div>
    </article>
  )
}
