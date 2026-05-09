import type { ReactElement } from "react";
import { Activity, Clock, Menu } from "lucide-react";
import { StrategyBadge } from "../ui/StrategyBadge";

interface TopbarProps {
  isRunning: boolean;
  tick: number;
}

export default function Topbar({ isRunning, tick }: TopbarProps): ReactElement {
  return (
    <header className="sticky top-0 z-20 flex min-h-16 items-center justify-between gap-4 border-b border-card-border bg-card/95 px-4 backdrop-blur md:px-6">
      <div className="flex items-center gap-3">
        <button type="button" className="dtwo-icon-button lg:hidden">
          <Menu size={18} />
        </button>
      </div>

      <div className="flex flex-wrap items-center justify-end gap-2">
        <StrategyBadge strategy="DTWO Joint" />
        <span
          className={[
            "inline-flex h-9 items-center gap-2 rounded-full border px-3 text-xs font-semibold",
            isRunning
              ? "border-success/20 bg-success-soft text-success"
              : "border-warning/25 bg-warning-soft text-warning",
          ].join(" ")}
        >
          <Activity size={14} />
          {isRunning ? "Running" : "Paused"}
        </span>
        <span className="hidden h-9 items-center gap-2 rounded-full border border-card-border bg-muted-soft px-3 text-xs font-medium text-muted sm:inline-flex">
          <Clock size={14} />
          Tick {tick.toLocaleString("en-US")}
        </span>
      </div>
    </header>
  );
}
