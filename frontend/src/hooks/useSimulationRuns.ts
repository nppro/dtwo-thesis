import { useQuery } from '@tanstack/react-query'
import { warehouseApi } from '../services/modules/WarehouseApiService'

export function useSimulationRuns() {
  return useQuery({
    queryKey: ['simulation-runs'],
    queryFn: () => warehouseApi.getSimulationRuns(),
    staleTime: 30_000,
  })
}
