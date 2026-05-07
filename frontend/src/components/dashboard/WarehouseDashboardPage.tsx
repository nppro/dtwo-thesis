import { useEffect, useMemo, useState, type ReactElement } from 'react'
import { AlertCircle } from 'lucide-react'
import { warehouseService } from '../../services/modules/WarehouseService'
import type {
  WarehouseCell,
  WarehouseCellStatus,
  WarehouseCellsResponse,
  NavWaypoint,
} from '../../types/warehouse'
import { BottomSimulationTimeline } from './warehouse/BottomSimulationTimeline'
import { FloatingMetricsPanel } from './warehouse/FloatingMetricsPanel'
import { FloatingSimulationControls } from './warehouse/FloatingSimulationControls'
import { SelectedObjectDrawer } from './warehouse/SelectedObjectDrawer'
import { SimulationTopbar } from './warehouse/SimulationTopbar'
import { WarehouseCanvasHero } from './warehouse/WarehouseCanvasHero'
import type {
  PickerAgentState,
  SelectedWarehouseObject,
  SimulationSpeed,
  WarehouseLayers,
  WarehouseLayoutLevel,
  WarehouseSceneBounds,
  WarehouseStrategy,
} from './warehouse/types'

function cellStatusForIndex(index: number): {
  status: WarehouseCellStatus
  occupancy: number
} {
  if (index % 37 === 0) return { status: 'blocked', occupancy: 1 }
  if (index % 17 === 0) return { status: 'reserved', occupancy: 1 }
  if (index % 11 === 0) return { status: 'occupied', occupancy: 1 }
  return { status: 'empty', occupancy: 0 }
}

function mapCells(response: WarehouseCellsResponse): WarehouseCell[] {
  return Object.entries(response.cells).flatMap(([level, levelCells]) => {
    const zLevel = Number(level)
    const levelBaseHeightCm = response.meta.level_heights_cm[level] ?? 0

    return levelCells.map((cell, index) => {
      const { status, occupancy } = cellStatusForIndex(index)
      const xMid = cell.x1 + Math.abs(cell.x2 - cell.x1) / 2
      const yMid = cell.y1 + Math.abs(cell.y2 - cell.y1) / 2
      const shelfId = getShelfId(yMid)
      const zone = getZone(xMid, yMid)

      const mappedCell = warehouseService.toWarehouseCell({
        cell,
        zLevel,
        shelfHeightCm: response.meta.shelf_height_cm,
        levelBaseHeightCm,
        index,
        status,
        occupancy,
      })

      return {
        ...mappedCell,
        shelfId,
        zone,
        itemId: status === 'occupied' ? `SKU-${zLevel}${String(index).padStart(4, '0')}` : undefined,
      }
    })
  })
}

function getShelfId(yCm: number): string {
  const shelfIndex = Math.min(24, Math.max(0, Math.floor(yCm / (1440 / 25))))

  if (shelfIndex < 7) {
    return `LC-${String(shelfIndex + 1).padStart(2, '0')}-LC-${String(shelfIndex + 2).padStart(2, '0')}`
  }

  if (shelfIndex < 16) {
    const start = shelfIndex + 1
    return `LC-${String(start).padStart(2, '0')}-LC-${String(start + 1).padStart(2, '0')}`
  }

  const start = shelfIndex - 8
  return `RC-${String(start).padStart(2, '0')}-RC-${String(start + 1).padStart(2, '0')}`
}

function getZone(xCm: number, yCm: number): string {
  if (yCm > 1180) return 'Zone E — Staging / Packing'
  if (xCm < 360 && yCm < 720) return 'Zone A — Upper-left Storage'
  if (xCm < 360) return 'Zone B — Lower-left Storage'
  if (xCm > 420 && yCm < 1000) return 'Zone C — Upper-right Storage'
  return 'Zone D — Main Corridor'
}

function getBounds(cells: readonly WarehouseCell[], waypoints: readonly NavWaypoint[]): WarehouseSceneBounds {
  if (cells.length === 0) {
    return { minX: -1, maxX: 1, minZ: -1, maxZ: 1, centerX: 0, centerZ: 0, width: 1, depth: 1 }
  }

  const xs = [
    ...cells.flatMap((cell) => [cell.source.x1, cell.source.x2]),
    ...waypoints.map((waypoint) => waypoint.x),
  ]
  const zs = [
    ...cells.flatMap((cell) => [cell.source.y1, cell.source.y2]),
    ...waypoints.map((waypoint) => waypoint.y),
  ]
  const minX = Math.min(...xs)
  const maxX = Math.max(...xs)
  const minZ = Math.min(...zs)
  const maxZ = Math.max(...zs)

  return {
    minX,
    maxX,
    minZ,
    maxZ,
    centerX: minX + (maxX - minX) / 2,
    centerZ: minZ + (maxZ - minZ) / 2,
    width: maxX - minX,
    depth: maxZ - minZ,
  }
}

const pickerAgents: readonly PickerAgentState[] = [
  {
    id: 'P-01',
    status: 'moving',
    position: [-35, 2.8, -48],
    route: [[-54, 0.3, -48], [-22, 0.3, -20], [26, 0.3, 12]],
    delayMinutes: 0,
    nextTarget: 'z1-128',
  },
  {
    id: 'P-02',
    status: 'picking',
    position: [24, 2.8, -34],
    route: [[16, 0.3, -58], [24, 0.3, -34], [46, 0.3, -14]],
    delayMinutes: 1,
    nextTarget: 'z2-044',
  },
  {
    id: 'P-03',
    status: 'idle',
    position: [42, 2.8, 58],
    route: [[38, 0.3, 44], [42, 0.3, 58]],
    delayMinutes: 0,
    nextTarget: 'Packing queue',
  },
  {
    id: 'P-04',
    status: 'blocked',
    position: [-5, 2.8, 28],
    route: [[-28, 0.3, 28], [-5, 0.3, 28], [18, 0.3, 34]],
    delayMinutes: 6,
    nextTarget: 'Zone D crossover',
  },
]

const defaultLayers: WarehouseLayers = {
  rackFrames: true,
  emptySlots: true,
  occupiedItems: true,
  cellIds: false,
  showAllLevels: true,
  highlightSelectedLevel: true,
  heatmap: true,
  pickerRoutes: true,
  zoneLabels: true,
  navigationGraph: false,
  skuDensity: false,
}

export default function WarehouseDashboardPage(): ReactElement {
  const [cells, setCells] = useState<WarehouseCell[]>([])
  const [waypoints, setWaypoints] = useState<NavWaypoint[]>([])
  const [selectedCellId, setSelectedCellId] = useState<string | null>(null)
  const [selectedObject, setSelectedObject] = useState<SelectedWarehouseObject>(null)
  const [searchTerm, setSearchTerm] = useState('')
  const [layout, setLayout] = useState<WarehouseLayoutLevel>('Z1.0')
  const [strategy, setStrategy] = useState<WarehouseStrategy>('DTWO Joint')
  const [dataset, setDataset] = useState('footwear')
  const [speed, setSpeed] = useState<SimulationSpeed>('1x')
  const [isRunning, setIsRunning] = useState(true)
  const [simulationSeconds, setSimulationSeconds] = useState(47 * 60 + 12)
  const [layers, setLayers] = useState<WarehouseLayers>(defaultLayers)
  const [isLayoutLoading, setIsLayoutLoading] = useState(true)
  const [isDetailLoading, setIsDetailLoading] = useState(false)
  const [isDrawerOpen, setIsDrawerOpen] = useState(false)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)

  useEffect(() => {
    if (!isRunning) return

    const multiplier = speed === '5x' ? 5 : speed === '2x' ? 2 : 1
    const intervalId = window.setInterval(() => {
      setSimulationSeconds((value) => value + multiplier)
    }, 1000)

    return () => window.clearInterval(intervalId)
  }, [isRunning, speed])

  useEffect(() => {
    let isMounted = true

    async function fetchLayout(): Promise<void> {
      setIsLayoutLoading(true)
      setErrorMessage(null)

      try {
        const response = await warehouseService.getWarehouseCells()
        const mappedCells = mapCells(response)

        if (!isMounted) return

        setCells(mappedCells)
        setWaypoints([...response.waypoints])
        setSelectedCellId(mappedCells[0]?.id ?? null)
      } catch {
        if (isMounted) {
          setErrorMessage('Unable to connect to the warehouse API.')
        }
      } finally {
        if (isMounted) {
          setIsLayoutLoading(false)
        }
      }
    }

    void fetchLayout()

    return () => {
      isMounted = false
    }
  }, [])

  useEffect(() => {
    if (!selectedCellId) return

    const cellId = selectedCellId
    let isMounted = true

    async function fetchCellDetail(): Promise<void> {
      setIsDetailLoading(true)
      setErrorMessage(null)

      try {
        const detail = await warehouseService.getWarehouseCell(cellId)
        const localCell = cells.find((cell) => cell.id === cellId)

        if (isMounted) {
          setSelectedObject({ type: 'cell', item: localCell ?? detail })
          setIsDrawerOpen(true)
        }
      } catch {
        if (isMounted) {
          setErrorMessage(`Unable to load cell ${cellId}.`)
        }
      } finally {
        if (isMounted) {
          setIsDetailLoading(false)
        }
      }
    }

    void fetchCellDetail()

    return () => {
      isMounted = false
    }
  }, [cells, selectedCellId])

  const bounds = useMemo(() => getBounds(cells, waypoints), [cells, waypoints])

  const matchingCells = useMemo(() => {
    const query = searchTerm.trim().toLowerCase()
    const source = query
      ? cells.filter((cell) => cell.id.toLowerCase().includes(query))
      : cells

    return source.slice(0, 90)
  }, [cells, searchTerm])

  const matchingPickers = useMemo(() => {
    const query = searchTerm.trim().toLowerCase()
    if (!query) return pickerAgents
    return pickerAgents.filter((picker) => picker.id.toLowerCase().includes(query))
  }, [searchTerm])

  const simulationTime = useMemo(() => {
    const minutes = Math.floor(simulationSeconds / 60)
    const seconds = simulationSeconds % 60
    return `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`
  }, [simulationSeconds])

  return (
    <div className="flex h-screen min-h-0 flex-col bg-background">
      {errorMessage ? (
        <div className="fixed right-6 top-20 z-50 flex max-w-sm items-start gap-3 rounded-2xl border border-danger/20 bg-danger-soft p-4 text-sm font-medium text-danger shadow-card">
          <AlertCircle size={18} className="mt-0.5 shrink-0" />
          <span>{errorMessage}</span>
        </div>
      ) : null}

      <SimulationTopbar
        layout={layout}
        strategy={strategy}
        dataset={dataset}
        isRunning={isRunning}
        simulationTime={simulationTime}
        speed={speed}
        onLayoutChange={setLayout}
        onStrategyChange={setStrategy}
        onDatasetChange={setDataset}
        onSpeedChange={setSpeed}
        onRunningChange={setIsRunning}
      />

      <WarehouseCanvasHero
        cells={cells}
        waypoints={waypoints}
        selectedCellId={selectedCellId}
        selectedObject={selectedObject}
        pickers={pickerAgents}
        layers={layers}
        layout={layout}
        bounds={bounds}
        isLoading={isLayoutLoading}
        isRunning={isRunning}
        onSelectCell={(cell) => {
          setSelectedCellId(cell.id)
          setIsDrawerOpen(true)
        }}
        onSelectPicker={(picker) => {
          setSelectedCellId(null)
          setSelectedObject({ type: 'picker', item: picker })
          setIsDrawerOpen(true)
        }}
      >
        <FloatingSimulationControls
          layout={layout}
          strategy={strategy}
          speed={speed}
          searchTerm={searchTerm}
          layers={layers}
          matchingCells={matchingCells}
          matchingPickers={matchingPickers}
          selectedCellId={selectedCellId}
          onLayoutChange={setLayout}
          onStrategyChange={setStrategy}
          onSpeedChange={setSpeed}
          onSearchTermChange={setSearchTerm}
          onLayersChange={setLayers}
          onCellSelect={(cellId) => {
            setSelectedCellId(cellId)
            setIsDrawerOpen(true)
          }}
          onPickerSelect={(picker) => {
            setSelectedCellId(null)
            setSelectedObject({ type: 'picker', item: picker })
            setIsDrawerOpen(true)
          }}
        />

        <FloatingMetricsPanel onOpenDetails={() => setIsDrawerOpen(true)} />
        <SelectedObjectDrawer
          open={isDrawerOpen}
          selectedObject={selectedObject}
          isLoading={isDetailLoading}
          onClose={() => setIsDrawerOpen(false)}
        />
        <BottomSimulationTimeline />
      </WarehouseCanvasHero>
    </div>
  )
}
