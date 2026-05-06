import { useState, type ReactElement } from 'react'
import AppShell from './components/layout/AppShell'
import ComparisonDashboard from './components/dashboard/ComparisonDashboard'
import OverviewDashboard from './components/dashboard/OverviewDashboard'
import ResearchDashboard from './components/dashboard/ResearchDashboard'
import ThesisSummaryDashboard from './components/dashboard/ThesisSummaryDashboard'
import { SimulationPanel } from './components/simulation/SimulationPanel'
import type { AppView } from './types/navigation'

export default function App(): ReactElement {
  const [activeView, setActiveView] = useState<AppView>('overview')

  function renderView(): ReactElement {
    if (activeView === 'comparison') {
      return <ComparisonDashboard />
    }

    if (activeView === 'simulation') {
      return (
        <div className="mx-auto flex max-w-[1600px] flex-col gap-6">
          <div>
            <h1 className="dtwo-page-title">Simulation Dashboard</h1>
            <p className="mt-2 max-w-3xl text-sm leading-6 text-muted">
              Light-theme operational simulation surface prepared for the React
              Three Fiber warehouse scene.
            </p>
          </div>
          <SimulationPanel title="Live Warehouse Digital Twin" />
        </div>
      )
    }

    if (activeView === 'research' || activeView.startsWith('rq')) {
      return <ResearchDashboard activeView={activeView} />
    }

    if (
      activeView === 'datasets' ||
      activeView === 'exported-results' ||
      activeView === 'settings'
    ) {
      return (
        <ThesisSummaryDashboard
          title={
            activeView === 'datasets'
              ? 'Datasets'
              : activeView === 'exported-results'
                ? 'Exported Results'
                : 'Settings'
          }
        />
      )
    }

    return <OverviewDashboard />
  }

  return (
    <AppShell activeView={activeView} onNavigate={setActiveView}>
      {renderView()}
    </AppShell>
  )
}
