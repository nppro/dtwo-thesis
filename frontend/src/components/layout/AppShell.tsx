import { useEffect, useState, type ReactElement, type ReactNode } from 'react'
import type { AppView } from '../../types/navigation'
import Sidebar from './Sidebar'
import Topbar from './Topbar'

interface AppShellProps {
  activeView: AppView
  onNavigate: (view: AppView) => void
  children: ReactNode
}

export default function AppShell({
  activeView,
  onNavigate,
  children,
}: AppShellProps): ReactElement {
  const [tick, setTick] = useState(12840)
  const [isRunning] = useState(true)

  useEffect(() => {
    const intervalId = window.setInterval(() => {
      setTick((currentTick) => currentTick + 4)
    }, 2000)

    return () => window.clearInterval(intervalId)
  }, [])

  const isSimulation = activeView === 'simulation'

  return (
    <div className="flex min-h-full bg-background text-foreground">
      <Sidebar activeView={activeView} onNavigate={onNavigate} collapsed={isSimulation} />
      <div className="flex min-w-0 flex-1 flex-col">
        {isSimulation ? null : <Topbar isRunning={isRunning} tick={tick} />}
        <main className={isSimulation ? 'flex-1 overflow-hidden' : 'flex-1 px-4 py-6 md:px-6 lg:px-8'}>
          {children}
        </main>
      </div>
    </div>
  )
}
