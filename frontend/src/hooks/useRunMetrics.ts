import { useQuery } from '@tanstack/react-query'
import { warehouseApi } from '../services/modules/WarehouseApiService'

export function useRunMetrics(runUuid: string | null) {
  return useQuery({
    queryKey: ['run-metrics', runUuid],
    queryFn: () => warehouseApi.getRunMetrics(runUuid!),
    enabled: !!runUuid,
    refetchInterval: 2_000,    // poll every 2 s while panel open
  })
}
