import { useCallback, useEffect, useMemo, useState } from 'react'
import { fetchWarehouseScene, fetchWaveStatus } from '../services/warehouseSceneApi'
import type {
  DynamicCellState,
  PickerState,
  SceneLayers,
  WarehouseLevel,
  WarehouseSceneResponse,
  WaveStatusResponse,
} from '../types/warehouseScene'
import { createSceneMapper } from '../utils/sceneUnits'
import { useWarehouseWebSocket } from './useWarehouseWebSocket'

const defaultLayers: SceneLayers = {
  shelfRows: true,
  emptyCells: false,
  occupiedItems: true,
  corridors: true,
  aisleSegments: true,
  pickers: true,
  congestion: true,
  labels: true,
}

function cellStatusId(cell: { readonly loc_id?: string; readonly cell_id?: string; readonly id?: string }): string | null {
  return cell.loc_id ?? cell.cell_id ?? cell.id ?? null
}

function buildStatusMap(waveStatus: WaveStatusResponse): Record<string, DynamicCellState> {
  const next: Record<string, DynamicCellState> = {}

  for (const cell of waveStatus.cells) {
    const id = cellStatusId(cell)
    if (!id) continue

    next[id] = {
      status: cell.status ?? (cell.occupied ? 'occupied' : 'empty'),
      itemId: cell.item_id,
      occupied: cell.occupied,
    }
  }

  return next
}

export function useWarehouseScene() {
  const [scene, setScene] = useState<WarehouseSceneResponse | null>(null)
  const [sceneLoading, setSceneLoading] = useState(true)
  const [sceneError, setSceneError] = useState<string | null>(null)
  const [sceneRequestKey, setSceneRequestKey] = useState(0)

  const [selectedWaveId, setSelectedWaveId] = useState(42)
  const [waveStatus, setWaveStatus] = useState<WaveStatusResponse | null>(null)
  const [waveLoading, setWaveLoading] = useState(false)
  const [waveError, setWaveError] = useState<string | null>(null)
  const [waveRequestKey, setWaveRequestKey] = useState(0)

  const [selectedLevel, setSelectedLevel] = useState<WarehouseLevel>('1')
  const [showAllLevels, setShowAllLevels] = useState(true)
  const [layers, setLayers] = useState<SceneLayers>(defaultLayers)
  const [selectedCellId, setSelectedCellId] = useState<string | null>(null)
  const [dynamicCellStatusById, setDynamicCellStatusById] = useState<Record<string, DynamicCellState>>({})
  const [pickersByOperatorCode, setPickersByOperatorCode] = useState<Record<string, PickerState>>({})
  const [congestionByAisleLabel, setCongestionByAisleLabel] = useState<Record<string, number>>({})

  useEffect(() => {
    const controller = new AbortController()
    setSceneLoading(true)
    setSceneError(null)

    fetchWarehouseScene(controller.signal)
      .then((response) => {
        setScene(response)
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setSceneError(error instanceof Error ? error.message : 'Unable to load warehouse scene.')
      })
      .finally(() => {
        if (!controller.signal.aborted) setSceneLoading(false)
      })

    return () => controller.abort()
  }, [sceneRequestKey])

  useEffect(() => {
    const controller = new AbortController()
    setWaveLoading(true)
    setWaveError(null)

    fetchWaveStatus(selectedWaveId, controller.signal)
      .then((response) => {
        setWaveStatus(response)
        setDynamicCellStatusById(buildStatusMap(response))
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setWaveError(error instanceof Error ? error.message : 'Unable to load wave status.')
      })
      .finally(() => {
        if (!controller.signal.aborted) setWaveLoading(false)
      })

    return () => controller.abort()
  }, [selectedWaveId, waveRequestKey])

  const mapper = useMemo(() => (scene ? createSceneMapper(scene.bounds) : null), [scene])

  const onCellStatusUpdate = useCallback(
    (updater: (previous: Record<string, DynamicCellState>) => Record<string, DynamicCellState>) => {
      setDynamicCellStatusById(updater)
    },
    [],
  )

  const onPickerUpdate = useCallback(
    (updater: (previous: Record<string, PickerState>) => Record<string, PickerState>) => {
      setPickersByOperatorCode(updater)
    },
    [],
  )

  const onCongestionUpdate = useCallback(
    (updater: (previous: Record<string, number>) => Record<string, number>) => {
      setCongestionByAisleLabel(updater)
    },
    [],
  )

  const socketStatus = useWarehouseWebSocket({
    selectedWaveId,
    scene,
    mapper,
    onCellStatusUpdate,
    onPickerUpdate,
    onCongestionUpdate,
  })

  const metrics = useMemo(
    () => ({
      totalCells: waveStatus?.total_cells ?? 0,
      occupied: waveStatus?.occupied ?? 0,
      empty: waveStatus?.empty ?? 0,
    }),
    [waveStatus],
  )

  return {
    scene,
    sceneLoading,
    sceneError,
    retryScene: () => setSceneRequestKey((value) => value + 1),
    selectedWaveId,
    setSelectedWaveId,
    waveStatus,
    waveLoading,
    waveError,
    retryWave: () => setWaveRequestKey((value) => value + 1),
    selectedLevel,
    setSelectedLevel,
    showAllLevels,
    setShowAllLevels,
    layers,
    setLayers,
    selectedCellId,
    setSelectedCellId,
    dynamicCellStatusById,
    pickersByOperatorCode,
    congestionByAisleLabel,
    socketStatus,
    metrics,
    mapper,
  }
}
