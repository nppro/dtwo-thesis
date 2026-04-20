/**
 * Fetches service health status from the DTWO API.
 * Called by React Query in Dashboard.jsx every 10 seconds.
 */
export async function fetchServices() {
  const res = await fetch('/api/health')
  if (!res.ok) throw new Error(`API returned ${res.status}`)
  const data = await res.json()

  // Normalize /health response into the shape ServiceCard expects
  return {
    services: [
      {
        name: 'API Gateway',
        icon: 'server',
        version: data.version ?? '0.1.0',
        status: data.status === 'ok' ? 'ok' : 'error',
        detail: `FastAPI ${data.stack?.python ?? 'Python 3.12'}`,
      },
      {
        name: 'Database',
        icon: 'database',
        version: data.stack?.database ?? 'PostgreSQL 18.3',
        status: data.status === 'ok' ? 'ok' : 'error',
        detail: `Driver: ${data.stack?.driver ?? 'psycopg 3.3.2'}`,
      },
      {
        name: 'Simulation Engine',
        icon: 'cpu',
        version: 'SimPy 4.x',
        status: 'loading',
        detail: 'Discrete-event warehouse simulation',
      },
      {
        name: 'ML Engine',
        icon: 'monitor',
        version: 'scikit-learn 1.5',
        status: 'loading',
        detail: 'Congestion predictor — GBT (F1=0.851)',
      },
    ],
  }
}
