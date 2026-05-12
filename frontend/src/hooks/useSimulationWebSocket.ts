import { useEffect, useRef, useState, useCallback } from 'react'
import { EnvConfig } from '../config/env'
import type { WebSocketMessage, WebSocketStateUpdate, WebSocketAlert } from '../types/warehouse'

const WS_BASE = EnvConfig.apiBaseUrl.replace(/^http/, 'ws')
const BACKOFF = [1000, 2000, 4000, 8000, 16000] as const

export interface WSHookResult {
  wsState: WebSocketStateUpdate | null
  alerts: Array<WebSocketAlert & { id: number }>
  isConnected: boolean
}

export function useSimulationWebSocket(runUuid: string | null): WSHookResult {
  const [wsState, setWsState]       = useState<WebSocketStateUpdate | null>(null)
  const [alerts, setAlerts]         = useState<Array<WebSocketAlert & { id: number }>>([])
  const [isConnected, setConnected] = useState(false)

  const wsRef    = useRef<WebSocket | null>(null)
  const retry    = useRef(0)
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  const dismissAlert = useCallback((id: number) => {
    setAlerts(a => a.filter(x => x.id !== id))
  }, [])

  useEffect(() => {
    if (!runUuid) return

    function connect() {
      const ws = new WebSocket(`${WS_BASE}/ws/simulation/${runUuid}`)
      wsRef.current = ws

      ws.onopen = () => {
        setConnected(true)
        retry.current = 0
      }

      ws.onclose = () => {
        setConnected(false)
        if (retry.current < BACKOFF.length) {
          timerRef.current = setTimeout(connect, BACKOFF[retry.current++])
        }
      }

      ws.onmessage = e => {
        const msg: WebSocketMessage = JSON.parse(e.data as string)
        if (msg.type === 'state_update') setWsState(msg)
        if (msg.type === 'alert') {
          const id = Date.now()
          setAlerts(a => [...a, { ...msg, id }])
          setTimeout(() => dismissAlert(id), 8000)
        }
      }
    }

    connect()

    return () => {
      if (timerRef.current) clearTimeout(timerRef.current)
      wsRef.current?.close()
    }
  }, [runUuid, dismissAlert])

  return { wsState, alerts, isConnected }
}
