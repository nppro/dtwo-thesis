export type ServiceIcon = 'database' | 'server' | 'cpu' | 'monitor'

export type ServiceStatus = 'ok' | 'error' | 'loading'

export interface ServiceHealth {
  name: string
  icon: ServiceIcon
  status: ServiceStatus
  detail: string
  version?: string
}

export interface ServicesHealthResponse {
  services: ServiceHealth[]
}

