import * as THREE from "three";
import type {
  RackDescriptor,
  WarehouseLayout,
  ZoneDescriptor,
} from "../../../types/warehouse";

// Internal API/layout coordinates are centimetres. Rendering uses metres.
export const SCALE_FACTOR = 0.01;
export const DRAWING_WIDTH_UNITS = 2600;
export const DRAWING_DEPTH_UNITS = 3000;
export const DRAWING_RACK_WIDTH_UNITS = 47.5;
export const DRAWING_RACK_LARGE_WIDTH_UNITS = 144.5;
export const DRAWING_AISLE_GAP_UNITS = 154;
export const FLOOR_GRID_INTERVAL_UNITS = 100;
export const DRAWING_RACK_FULL_WIDTH = 880;
export const RACK_WIDTH_X = 60;
export const DRAWING_VERTICAL_OFFSETS = {
  fullDepth: 1888,
  upperGap: 116,
  lowerGap: 58,
} as const;

// 2. Thông số Offset an toàn (Buffer)
// Dựa trên Z1.0, khoảng cách từ tường dưới đến kệ đầu tiên
export const Z_OFFSET_CM = 500;
// export const X_OFFSET_CM = 250;

export interface WarehouseBounds {
  xMin: number;
  xMax: number;
  yMin: number;
  yMax: number;
  xCenter: number;
  yCenter: number;
  width: number;
  depth: number;
}

/**
 * Hàm này xây dựng "Cái khung" nhà kho cố định.
 * Điểm (0,0,0) trong Three.js sẽ nằm chính xác tại tâm của hình chữ nhật 26x30m này.
 */
export function getWarehouseBounds(): WarehouseBounds {
  const xCenter = DRAWING_WIDTH_UNITS / 2;
  const yCenter = DRAWING_DEPTH_UNITS / 2;
  const yMin = 0;

  return {
    xMin: 0,
    xMax: DRAWING_WIDTH_UNITS,
    yMin,
    yMax: DRAWING_DEPTH_UNITS,
    xCenter: xCenter,
    yCenter: yCenter,
    width: DRAWING_WIDTH_UNITS,
    depth: DRAWING_DEPTH_UNITS,
  };
}

export function getSceneOffset(bounds: WarehouseBounds): THREE.Vector3 {
  return new THREE.Vector3(
    -bounds.xCenter * SCALE_FACTOR,
    0,
    -bounds.yCenter * SCALE_FACTOR,
  );
}

export function toScenePosition(
  x: number,
  y: number,
  z: number,
  bounds: WarehouseBounds,
): THREE.Vector3 {
  return new THREE.Vector3(
    (x - bounds.xCenter) * SCALE_FACTOR,
    z * SCALE_FACTOR,
    (y - bounds.yCenter) * SCALE_FACTOR,
  );
}

/**
 * Convert API warehouse coordinates (centimetres) to Three.js world space (metres).
 *
 * Use this for rack geometry, zone slabs, corridor strips, and aisle segments —
 * objects whose positions come from the database (already in physical coordinates).
 *
 * @param x_cm  API x coordinate in centimetres
 * @param z_cm  API y/z coordinate in centimetres (warehouse Y → Three.js Z)
 * @returns     { x, z } in metres
 */
export function convertApiToWorld(
  x_cm: number,
  z_cm: number,
  bounds: WarehouseBounds,
): { x: number; y: number; z: number } {
  return {
    x: (bounds.xCenter - x_cm) * SCALE_FACTOR,
    y: 0, // Assuming no change in y-coordinate
    z: (z_cm + Z_OFFSET_CM - bounds.yCenter) * SCALE_FACTOR,
  };
}

/**
 * Convert API navigation node coordinates (centimetres) to Three.js world space (metres).
 *
 * Use this ONLY for waypoints from Support_Points_Navigation.csv —
 * objects whose z position comes from the navigation dataset, not from
 * physical rack layout, and therefore need the safety-buffer Z-offset applied.
 *
 * @param x_cm  API x coordinate in centimetres
 * @param z_cm  API z/y coordinate in centimetres
 * @returns     { x, z } in metres, with Z_OFFSET_CM applied
 */
// ─────────────────────────────────────────────────────────────────────────────
// Dataset → drawing coordinate mapping
//
// RackLayer does NOT render racks at their raw dataset coordinates: each zone's
// rack rows are re-centred at a stylised "drawing" position
//   visualCenterX = zone.x_min_cm + zone.x_max_cm / 2 + ZONE_EXTRA_OFFSET
// and widened to DRAWING_RACK_FULL_WIDTH (880 cm).
//
// Picker-route waypoints, heatmap segments, and aisle geometry come from the
// database in raw dataset coordinates (x ∈ ~[66, 686] cm), so they must be
// mapped through the SAME transform or they cluster in a corner of the floor.
//
// The mapper is piecewise-linear on x, anchored so that each storage zone's
// dataset x-range [x_min, x_max] lands exactly on its visual rack-row span
// [visualCenterX − 440, visualCenterX + 440]. y passes through unchanged
// (rack rows keep their raw y_center_cm).
// ─────────────────────────────────────────────────────────────────────────────

/** Visual aisle width used by RackLayer when offsetting the left block. */
export const ZONE_AISLE_WIDTH = 200;

/** Per-zone x offset applied by RackLayer.calculateRackPositionByZone. */
export const ZONE_EXTRA_OFFSET: Record<string, number> = {
  left_upper:  ZONE_AISLE_WIDTH * 2.5,
  left_lower:  ZONE_AISLE_WIDTH * 2.5,
  right_lower: DRAWING_RACK_FULL_WIDTH + DRAWING_AISLE_GAP_UNITS,
};

/**
 * Visual centre x (drawing cm, pre-mirror) of a zone's rack rows.
 * MUST stay numerically identical to RackLayer.calculateRackPositionByZone —
 * RackLayer delegates here so the two cannot drift apart.
 */
export function getZoneVisualCenterX(zone: ZoneDescriptor): number {
  return (
    zone.x_min_cm + zone.x_max_cm / 2 + (ZONE_EXTRA_OFFSET[zone.zone_key] ?? 0)
  );
}

/**
 * Corridor x positions in dataset cm — LC / CC / RC.
 * Mirrors LC_X / CC_X / RC_X in simulation/warehouse_graph.py
 * (confirmed from Support_Points_Navigation.csv).
 */
export const CORRIDOR_X_CM: readonly number[] = [66, 403, 686];

export type DatasetXMapper = (x_cm: number) => number;

/**
 * Build a piecewise-linear mapper from dataset x (cm) to drawing x (cm).
 *
 * Each storage block's TRUE dataset extent maps onto its visual rack-row
 * span [center − 440, center + 440]. Extents are taken from rack geometry
 * (x_center_cm ± x_span_cm / 2), NOT zone bounds — zones include corridor
 * padding that storage locations never reach (left zone ends at x = 403 but
 * the last column ends at 368; the right block starts at 403, not 434).
 * Anchoring to zone bounds compresses/shifts heat planes and routes
 * relative to the rendered carton columns.
 *
 * Values between blocks are interpolated (covers the CC corridor);
 * values outside (LC, RC, depot) extrapolate with the adjacent block's
 * scale. Returns the identity function when zones are unavailable.
 */
export function buildDatasetToDrawingX(
  zones: readonly ZoneDescriptor[],
  racks: readonly RackDescriptor[] = [],
): DatasetXMapper {
  const left  = zones.find((z) => z.zone_key === "left_upper")
             ?? zones.find((z) => z.zone_key === "left_lower");
  const right = zones.find((z) => z.zone_key === "right_lower");
  if (!left || !right) return (x) => x;

  const half = DRAWING_RACK_FULL_WIDTH / 2;
  const cL = getZoneVisualCenterX(left);
  const cR = getZoneVisualCenterX(right);

  // True dataset extent of a block from rack geometry; zone bounds fallback.
  const extent = (
    block: "left" | "right",
    fallback: readonly [number, number],
  ): readonly [number, number] => {
    let min = Infinity;
    let max = -Infinity;
    for (const r of racks) {
      if (r.block !== block) continue;
      min = Math.min(min, r.x_center_cm - r.x_span_cm / 2);
      max = Math.max(max, r.x_center_cm + r.x_span_cm / 2);
    }
    return min < max ? [min, max] : fallback;
  };

  const [lMin, lMax] = extent("left",  [left.x_min_cm,  left.x_max_cm]);
  const [rMin, rMax] = extent("right", [right.x_min_cm, right.x_max_cm]);

  // Anchor points sorted by dataset x: (dataset x, drawing x)
  const anchors: ReadonlyArray<readonly [number, number]> = [
    [lMin, cL - half],
    [lMax, cL + half],
    [rMin, cR - half],
    [rMax, cR + half],
  ];

  return (x: number): number => {
    // Find bracketing segment; extrapolate at the ends.
    let i = 0;
    while (i < anchors.length - 2 && x > anchors[i + 1][0]) i++;
    const [x0, d0] = anchors[i];
    const [x1, d1] = anchors[i + 1];
    const slope = x1 !== x0 ? (d1 - d0) / (x1 - x0) : 1;
    return d0 + (x - x0) * slope;
  };
}

export function convertNavToWorld(
  x_cm: number,
  z_cm: number,
  bounds: WarehouseBounds,
): { x: number; z: number } {
  return {
    x: (bounds.xCenter - x_cm) * SCALE_FACTOR,
    // Áp dụng Z_OFFSET_CM sau đó mới trừ đi tâm
    z: (z_cm + Z_OFFSET_CM - bounds.yCenter) * SCALE_FACTOR,
  };
}
