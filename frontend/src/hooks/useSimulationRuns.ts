import { useQuery } from '@tanstack/react-query'
import { warehouseApi } from '../services/modules/WarehouseApiService'

interface UseSimulationRunsOpts {
  hasData?: boolean
  rqTag?: string
  conditionLabel?: string
  status?: string
  limit?: number
}

export function useSimulationRuns(opts: UseSimulationRunsOpts = {}) {
  return useQuery({
    queryKey: ['simulation-runs', opts],
    queryFn: () => warehouseApi.getSimulationRuns(opts),
    staleTime: 30_000,
    select: data => data.runs,
  })
}

export function useDemoRun(rqTag = 'RQ1', conditionLabel?: string) {
  return useQuery({
    queryKey: ['simulation-runs-demo', rqTag, conditionLabel],
    queryFn: () => warehouseApi.getDemoRun(rqTag, conditionLabel),
    staleTime: 60_000,
    retry: false,
  })
}
