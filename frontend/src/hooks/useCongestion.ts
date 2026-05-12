import { useQuery } from '@tanstack/react-query'
import { warehouseApi } from '../services/modules/WarehouseApiService'

export function useCongestion(runUuid: string | null, enabled: boolean) {
  return useQuery({
    queryKey: ['congestion-live', runUuid],
    queryFn: () => warehouseApi.getCongestionLive(runUuid!),
    enabled: !!runUuid && enabled,
    refetchInterval: 500,
    staleTime: 0,
  })
}
