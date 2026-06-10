import * as THREE from "three";
import type { RouteWaypoint } from "../../../types/warehouse";
import {
  convertApiToWorld,
  getWarehouseBounds,
  SCALE_FACTOR,
  type WarehouseBounds,
} from "./SceneCoordinates";

/** Route segment colours keyed by destination waypoint event_type. */
const EVENT_COLORS: Record<RouteWaypoint["event_type"], number> = {
  pick: 0x22d3a0, // teal
  blocked: 0xef4444, // red
  resume: 0xfbbf24, // amber
  depart: 0x94a3b8, // slate — transit out of staging
  arrive: 0x94a3b8, // slate — transit between picks / return
};

const TUBE_RADIUS_CM = 4;
const BASE_HEIGHT_CM = 12;

/**
 * Staging area bounding box (warehouse coordinates, centimetres).
 * From seed_3d_geometry.py: zone_key="staging",
 * x ∈ [403, 686] cm, y ∈ [0, 540] cm.
 */
export const STAGING_BOUNDS_CM = {
  xMin: 403,
  xMax: 686,
  yMin: 0,
  yMax: 540,
} as const;

/** Deterministic pseudo-random in [0, 1) — stable per operator index. */
export function stagingScatter(n: number): number {
  const x = Math.sin(n * 127.1 + 311.7) * 43758.5453;
  return x - Math.floor(x);
}

/**
 * PickerRouteLayer — renders one animated tube path per operator,
 * coloured by route event type. Consecutive waypoints sharing the same
 * colour are merged into a single CatmullRomCurve3 / TubeGeometry chunk
 * so each operator's path is a small number of draw calls.
 */
export class PickerRouteLayer {
  private group: THREE.Group;
  private bounds: WarehouseBounds;
  private tubes: THREE.Mesh[] = [];

  constructor(scene: THREE.Object3D) {
    this.group = new THREE.Group();
    this.group.name = "picker_routes";
    this.bounds = getWarehouseBounds();
    scene.add(this.group);
  }

  /**
   * Replace all rendered routes. `routes` holds one waypoint array per
   * operator (up to 22). Operators whose fetch failed or returned no
   * waypoints should be passed as empty arrays or omitted.
   */
  loadRoutes(routes: RouteWaypoint[][]): void {
    this.clearTubes();

    routes.forEach((waypoints, opIndex) => {
      if (!waypoints || waypoints.length < 2) return;
      const sorted = [...waypoints].sort((a, b) => a.order - b.order);
      // Small per-operator height offset to reduce z-fighting between paths
      const heightOffset = (opIndex % 5) * 3;

      // Split the path into chunks of consecutive same-colour segments.
      // Segment i (between wp[i] and wp[i+1]) is coloured by wp[i+1].event_type.
      let chunkPoints: THREE.Vector3[] = [this.toWorld(sorted[0], heightOffset)];
      let chunkColor = EVENT_COLORS[sorted[1].event_type];

      for (let i = 1; i < sorted.length; i++) {
        const color = EVENT_COLORS[sorted[i].event_type];
        const point = this.toWorld(sorted[i], heightOffset);
        if (color !== chunkColor) {
          chunkPoints.push(point);
          this.addTube(chunkPoints, chunkColor);
          chunkPoints = [point];
          chunkColor = color;
        } else {
          chunkPoints.push(point);
        }
      }
      if (chunkPoints.length >= 2) this.addTube(chunkPoints, chunkColor);
    });
  }

  private toWorld(wp: RouteWaypoint, heightOffsetCm: number): THREE.Vector3 {
    const pos = convertApiToWorld(wp.x_cm, wp.y_cm, this.bounds);
    const y = (Math.max(wp.z_cm, BASE_HEIGHT_CM) + heightOffsetCm) * SCALE_FACTOR;
    return new THREE.Vector3(pos.x, y, pos.z);
  }

  private addTube(points: THREE.Vector3[], color: number): void {
    if (points.length < 2) return;
    const curve = new THREE.CatmullRomCurve3(points);
    const geometry = new THREE.TubeGeometry(
      curve,
      Math.max(points.length * 4, 8),
      TUBE_RADIUS_CM * SCALE_FACTOR,
      6,
      false,
    );
    const material = new THREE.MeshLambertMaterial({
      color,
      transparent: true,
      opacity: 0.85,
    });
    const mesh = new THREE.Mesh(geometry, material);
    this.tubes.push(mesh);
    this.group.add(mesh);
  }

  private clearTubes(): void {
    for (const tube of this.tubes) {
      this.group.remove(tube);
      tube.geometry.dispose();
      (tube.material as THREE.Material).dispose();
    }
    this.tubes = [];
  }

  setVisible(v: boolean): void {
    this.group.visible = v;
  }

  dispose(): void {
    this.clearTubes();
    this.group.parent?.remove(this.group);
  }
}
