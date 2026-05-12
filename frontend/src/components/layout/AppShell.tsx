import { useEffect, useState, type ReactElement, type ReactNode } from "react";
import type { AppView } from "../../types/navigation";
import Sidebar from "./Sidebar";
import Topbar from "./Topbar";

interface AppShellProps {
  activeView: AppView;
  onNavigate: (view: AppView) => void;
  children: ReactNode;
}

export default function AppShell({
  activeView,
  onNavigate,
  children,
}: AppShellProps): ReactElement {
  const [tick, setTick] = useState(12840);
  const [isRunning] = useState(true);
  const isSimulationFocus = activeView === 'simulation';

  useEffect(() => {
    const intervalId = window.setInterval(() => {
      setTick((currentTick) => currentTick + 4);
    }, 2000);

    return () => window.clearInterval(intervalId);
  }, []);

  useEffect(() => {
    if (!isSimulationFocus) return;

    const previousBodyOverflow = document.body.style.overflow;
    const previousHtmlOverflow = document.documentElement.style.overflow;
    document.body.style.overflow = 'hidden';
    document.documentElement.style.overflow = 'hidden';

    const resizeId = window.setTimeout(() => {
      window.dispatchEvent(new Event('resize'));
    }, 260);

    return () => {
      document.body.style.overflow = previousBodyOverflow;
      document.documentElement.style.overflow = previousHtmlOverflow;
      window.clearTimeout(resizeId);
    };
  }, [isSimulationFocus]);

  return (
    <div
      className={[
        'flex bg-background text-foreground',
        isSimulationFocus ? 'h-screen overflow-hidden' : 'min-h-full',
      ].join(' ')}
    >
      <Sidebar
        activeView={activeView}
        onNavigate={onNavigate}
        collapsed={isSimulationFocus}
      />
      <div className="flex min-w-0 flex-1 flex-col">
        {!isSimulationFocus && <Topbar isRunning={isRunning} tick={tick} />}
        <main
          className={[
            'flex-1',
            isSimulationFocus ? 'min-h-0 overflow-hidden p-0' : 'px-4 py-6 md:px-6 lg:px-8',
          ].join(' ')}
        >
          {children}
        </main>
      </div>
    </div>
  );
}
