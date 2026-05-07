import type { WarehouseSceneResponse, WaveStatusResponse } from '../types/warehouseScene'

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000'
const WS_BASE_URL = import.meta.env.VITE_WS_BASE_URL ?? 'ws://localhost:8000'

export interface WarehouseSocketHandlers {
  readonly onOpen?: (event: Event) => void
  readonly onMessage?: (event: MessageEvent<string>) => void
  readonly onClose?: (event: CloseEvent) => void
  readonly onError?: (event: Event) => void
}

async function readJson<T>(response: Response, errorPrefix: string): Promise<T> {
  if (!response.ok) {
    throw new Error(`${errorPrefix}: ${response.status}`)
  }

  return response.json() as Promise<T>
}

export async function fetchWarehouseScene(signal?: AbortSignal): Promise<WarehouseSceneResponse> {
  const response = await fetch(`${API_BASE_URL}/api/warehouse/scene`, { signal })
  return readJson<WarehouseSceneResponse>(response, 'Failed to fetch warehouse scene')
}

export async function fetchWaveStatus(
  waveId: number,
  signal?: AbortSignal,
): Promise<WaveStatusResponse> {
  const response = await fetch(
    `${API_BASE_URL}/api/warehouse/scene/status?wave_id=${encodeURIComponent(String(waveId))}`,
    { signal },
  )
  return readJson<WaveStatusResponse>(response, 'Failed to fetch wave status')
}

export function createWarehouseSocket(handlers: WarehouseSocketHandlers): WebSocket {
  const socket = new WebSocket(`${WS_BASE_URL}/api/warehouse/ws`)
  socket.onopen = handlers.onOpen ?? null
  socket.onmessage = handlers.onMessage ?? null
  socket.onclose = handlers.onClose ?? null
  socket.onerror = handlers.onError ?? null
  return socket
}
