import { useEffect, useRef, type ReactElement, type MutableRefObject } from 'react'
import { SceneManager } from './scene/SceneManager'
import { useWarehouseLayout } from '../../hooks/useWarehouseLayout'
import type { AisleSegmentCongestion, LayerVisibility, RouteWaypoint } from '../../types/warehouse'

interface WarehouseCanvasProps {
  runUuid:            string | null
  layoutVersion:      string
  layerVisibility:    LayerVisibility
  congestionData:     readonly AisleSegmentCongestion[] | null
  pickerRoutes:       RouteWaypoint[][]
  replayTimeS:        number
  onCellSelect:       (label: string, rackId: string) => void
  onPickerSelect:     (segLabel: string, occupancy: number, blockingProb: number) => void
  onAccessPointClick: (label: string, belowY: number, aboveY: number) => void
  sceneManagerRef:    MutableRefObject<SceneManager | null>
}

export function WarehouseCanvas({
  layoutVersion,
  layerVisibility,
  congestionData,
  pickerRoutes,
  replayTimeS,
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

    const resizeToContainer = (): void => {
      const el = containerRef.current
      if (!el) return
      manager.resize(el.clientWidth, el.clientHeight)
    }

    const raf = window.requestAnimationFrame(resizeToContainer)
    const resizeId = window.setTimeout(resizeToContainer, 260)

    return () => {
      window.cancelAnimationFrame(raf)
      window.clearTimeout(resizeId)
      manager.destroy()
      sceneManagerRef.current = null
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [layout])   // rebuild only when layout changes

  useEffect(() => {
    function resize(): void {
      const el = containerRef.current
      if (!el) return
      sceneManagerRef.current?.resize(el.clientWidth, el.clientHeight)
    }

    window.addEventListener('resize', resize)
    const raf = window.requestAnimationFrame(resize)
    return () => {
      window.removeEventListener('resize', resize)
      window.cancelAnimationFrame(raf)
    }
  }, [sceneManagerRef])

  // Layer visibility
  useEffect(() => {
    sceneManagerRef.current?.setLayerVisibility(layerVisibility)
  }, [layerVisibility, sceneManagerRef])

  // Congestion data push — null/empty means the wave has not started yet,
  // so picker dots rest in the staging area instead of hiding
  useEffect(() => {
    if (congestionData && congestionData.length > 0) {
      sceneManagerRef.current?.updateCongestion(
        congestionData as AisleSegmentCongestion[],
        performance.now() * 0.001
      )
    } else {
      sceneManagerRef.current?.showStagingIdle()
    }
  }, [congestionData, sceneManagerRef])

  // Picker route push — re-runs when routes are fetched or scene rebuilds
  useEffect(() => {
    sceneManagerRef.current?.loadPickerRoutes(pickerRoutes)
  }, [pickerRoutes, layout, sceneManagerRef])

  // Replay time — advances picker head spheres along their tube paths
  useEffect(() => {
    sceneManagerRef.current?.setReplayTime(replayTimeS)
  }, [replayTimeS, sceneManagerRef])

  return (
    <div
      ref={containerRef}
      className="absolute inset-0 overflow-hidden"
      style={{ background: '#fafafa', cursor: 'grab' }}
    />
  )
}
