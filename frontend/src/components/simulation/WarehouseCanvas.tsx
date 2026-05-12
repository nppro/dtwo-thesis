import { useEffect, useRef, type ReactElement, type MutableRefObject } from 'react'
import { SceneManager } from './scene/SceneManager'
import { useWarehouseLayout } from '../../hooks/useWarehouseLayout'
import type { AisleSegmentCongestion, LayerVisibility } from '../../types/warehouse'

interface WarehouseCanvasProps {
  runUuid:            string | null
  layoutVersion:      string
  layerVisibility:    LayerVisibility
  congestionData:     readonly AisleSegmentCongestion[] | null
  onCellSelect:       (label: string, rackId: string) => void
  onPickerSelect:     (segLabel: string, occupancy: number, blockingProb: number) => void
  onAccessPointClick: (label: string, belowY: number, aboveY: number) => void
  sceneManagerRef:    MutableRefObject<SceneManager | null>
}

export function WarehouseCanvas({
  layoutVersion,
  layerVisibility,
  congestionData,
  onCellSelect,
  onPickerSelect,
  onAccessPointClick,
  sceneManagerRef,
}: WarehouseCanvasProps): ReactElement {
  const containerRef = useRef<HTMLDivElement>(null)
  const { data: layout } = useWarehouseLayout(layoutVersion)

  // Init scene once layout is available
  useEffect(() => {
    if (!layout || !containerRef.current) return
    const manager = new SceneManager()
    manager.init(containerRef.current, layout, {
      onCellSelect,
      onPickerSelect,
      onAccessPointClick,
    })
    sceneManagerRef.current = manager
    return () => {
      manager.destroy()
      sceneManagerRef.current = null
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [layout])   // rebuild only when layout changes

  // Layer visibility
  useEffect(() => {
    sceneManagerRef.current?.setLayerVisibility(layerVisibility)
  }, [layerVisibility, sceneManagerRef])

  // Congestion data push
  useEffect(() => {
    if (congestionData) {
      sceneManagerRef.current?.updateCongestion(
        congestionData as AisleSegmentCongestion[],
        performance.now() * 0.001
      )
    }
  }, [congestionData, sceneManagerRef])

  return (
    <div
      ref={containerRef}
      className="absolute inset-0 rounded-xl overflow-hidden"
      style={{ background: '#fafafa', cursor: 'grab' }}
    />
  )
}
