export default function StatusBanner({ services, isLoading }) {
  if (isLoading) {
    return (
      <div className="banner-warn">
        ◌ Checking system status...
      </div>
    )
  }

  const degraded = services.filter(s => s.status === 'error')

  if (degraded.length > 0) {
    return (
      <div className="banner-error">
        ✗ System Degraded —{' '}
        <strong>{degraded.length}</strong> service(s) affected:{' '}
        {degraded.map(s => s.name).join(', ')}
      </div>
    )
  }

  return (
    <div className="banner-ok">
      ✓ All Systems Operational
    </div>
  )
}
