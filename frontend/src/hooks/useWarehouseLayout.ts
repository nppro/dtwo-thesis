import { useQuery } from '@tanstack/react-query'
import { warehouseApi } from '../services/modules/WarehouseApiService'
import type { WarehouseLayout } from '../types/warehouse'

export function useWarehouseLayout(version = 'Z1.0') {
  return useQuery<WarehouseLayout>({
    queryKey: ['warehouse-layout', version],
    queryFn: () => warehouseApi.getLayout(version),
    staleTime: 60_000,         // static data — cache 60 s
    gcTime: 5 * 60_000,
  })
}
