import { useEffect, useRef, useState } from 'react'
import { createWarehouseSocket } from '../services/warehouseSceneApi'
import type {
  DynamicCellState,
  PickerState,
  SocketStatus,
  WarehouseSceneResponse,
} from '../types/warehouseScene'
import type { SceneMapper } from '../utils/sceneUnits'

type CellUpdateHandler = (updater: (previous: Record<string, DynamicCellState>) => Record<string, DynamicCellState>) => void
type PickerUpdateHandler = (updater: (previous: Record<string, PickerState>) => Record<string, PickerState>) => void
type CongestionUpdateHandler = (updater: (previous: Record<string, number>) => Record<string, number>) => void

interface UseWarehouseWebSocketArgs {
  readonly selectedWaveId: number
  readonly scene: WarehouseSceneResponse | null
  readonly mapper: SceneMapper | null
  readonly onCellStatusUpdate: CellUpdateHandler
  readonly onPickerUpdate: PickerUpdateHandler
  readonly onCongestionUpdate: CongestionUpdateHandler
}

interface IncomingCellUpdate {
  readonly cell_id?: string
  readonly loc_id?: string
  readonly id?: string
  readonly status?: string
  readonly item_id?: string | null
  readonly occupied?: boolean
}

interface IncomingMessage {
  readonly type?: string
  readonly wave_id?: number
  readonly updates?: readonly IncomingCellUpdate[]
  readonly operator_code?: string
  readonly status?: string
  readonly x?: number
  readonly y?: number
  readonly z_level?: number | string
  readonly aisle_label?: string
  readonly congestion_index?: number
}

function parseMessage(value: string): IncomingMessage | null {
  try {
    const parsed: unknown = JSON.parse(value)
    return typeof parsed === 'object' && parsed !== null ? (parsed as IncomingMessage) : null
  } catch {
    return null
  }
}

function getLevelHeightCm(scene: WarehouseSceneResponse | null, zLevel: number | string | undefined): number {
  if (!scene) return 0

  const level = String(zLevel ?? '1')
  const firstCell = scene.cells[level]?.[0]
  if (typeof firstCell?.cz === 'number') return firstCell.cz

  const shelfRow = scene.shelf_rows.find((row) => String(row.z_level ?? row.zLevel) === level)
  return typeof shelfRow?.height_cm === 'number' ? shelfRow.height_cm : 0
}

export function useWarehouseWebSocket({
  selectedWaveId,
  scene,
  mapper,
  onCellStatusUpdate,
  onPickerUpdate,
  onCongestionUpdate,
}: UseWarehouseWebSocketArgs): SocketStatus {
  const [socketStatus, setSocketStatus] = useState<SocketStatus>('idle')
  const retryRef = useRef(0)
  const reconnectTimeoutRef = useRef<number | null>(null)
  const socketRef = useRef<WebSocket | null>(null)

  useEffect(() => {
    if (!scene || !mapper) return undefined

    let disposed = false
    const activeMapper = mapper
    const activeScene = scene

    function connect(): void {
      // Guard: if the effect was already cleaned up (wave change or unmount),
      // do not create a new socket. Without this check a pending setTimeout can
      // fire after cleanup and subscribe to the previous wave_id.
      if (disposed) return
      setSocketStatus(retryRef.current > 0 ? 'reconnecting' : 'connecting')

      const socket = createWarehouseSocket({
        onOpen: () => {
          retryRef.current = 0
          setSocketStatus('open')
          socket.send(JSON.stringify({ type: 'subscribe_wave', wave_id: selectedWaveId }))
        },
        onMessage: (event) => {
          const message = parseMessage(event.data)
          if (!message) return
          if (typeof message.wave_id === 'number' && message.wave_id !== selectedWaveId) return

          if (message.type === 'cell_update') {
            const updates = message.updates ?? []
            onCellStatusUpdate((previous) => {
              const next = { ...previous }

              for (const update of updates) {
                const cellId = update.loc_id ?? update.cell_id ?? update.id
                if (!cellId) continue

                next[cellId] = {
                  status: update.status ?? (update.occupied ? 'occupied' : 'empty'),
                  itemId: update.item_id,
                  occupied: update.occupied,
                }
              }

              return next
            })
            return
          }

          if (message.type === 'picker_position' && message.operator_code) {
            const heightCm = getLevelHeightCm(activeScene, message.z_level)
            const position = activeMapper.cmToWorldPoint({
              x: message.x,
              y: message.y,
              z: heightCm + 18,
            })

            onPickerUpdate((previous) => ({
              ...previous,
              [message.operator_code as string]: {
                operatorCode: message.operator_code as string,
                status: message.status ?? 'moving',
                position,
                raw: {
                  x: message.x,
                  y: message.y,
                  z_level: message.z_level,
                },
              },
            }))
            return
          }

          if (
            message.type === 'congestion_update' &&
            message.aisle_label &&
            typeof message.congestion_index === 'number'
          ) {
            onCongestionUpdate((previous) => ({
              ...previous,
              [message.aisle_label as string]: message.congestion_index as number,
            }))
          }
        },
        onClose: () => {
          if (disposed) return
          setSocketStatus('closed')
          const delay = Math.min(8000, 1000 * 2 ** retryRef.current)
          retryRef.current += 1
          reconnectTimeoutRef.current = window.setTimeout(connect, delay)
        },
        onError: () => {
          if (!disposed) setSocketStatus('error')
        },
      })

      socketRef.current = socket
    }

    connect()

    return () => {
      disposed = true
      if (reconnectTimeoutRef.current !== null) {
        window.clearTimeout(reconnectTimeoutRef.current)
      }

      const socket = socketRef.current
      if (socket && socket.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify({ type: 'unsubscribe' }))
      }
      socket?.close()
      socketRef.current = null
    }
  }, [mapper, onCellStatusUpdate, onCongestionUpdate, onPickerUpdate, scene, selectedWaveId])

  return socketStatus
}
