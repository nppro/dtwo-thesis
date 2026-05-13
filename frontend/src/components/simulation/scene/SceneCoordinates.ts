import * as THREE from "three";
import type { WarehouseLayout } from "../../../types/warehouse";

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
