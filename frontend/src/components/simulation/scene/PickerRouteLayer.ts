import * as THREE from "three";
import type { RouteWaypoint, WarehouseLayout } from "../../../types/warehouse";
import {
  buildDatasetToDrawingX,
  convertApiToWorld,
  CORRIDOR_X_CM,
  getWarehouseBounds,
  SCALE_FACTOR,
  type DatasetXMapper,
  type WarehouseBounds,
} from "./SceneCoordinates";

/** Route segment colours keyed by destination waypoint event_type. */
const EVENT_COLORS: Record<RouteWaypoint["event_type"], number> = {
  pick:    0x22d3a0, // teal
  blocked: 0xef4444, // red
  resume:  0xfbbf24, // amber
  depart:  0x94a3b8, // slate
  arrive:  0x94a3b8, // slate
};

const TUBE_RADIUS_CM = 1.5;
const TUBE_OPACITY   = 0.55;
const BASE_HEIGHT_CM = 12;
const HEAD_RADIUS_CM = 10;

export const STAGING_BOUNDS_CM = {
  xMin: 403, xMax: 686,
  yMin: 0,   yMax: 540,
} as const;

/** Deterministic pseudo-random in [0, 1) — stable per operator index. */
export function stagingScatter(n: number): number {
  const x = Math.sin(n * 127.1 + 311.7) * 43758.5453;
  return x - Math.floor(x);
}

/**
 * PickerRouteLayer — renders one animated tube path per operator,
 * coloured by route event type, plus a moving "head" sphere that tracks
 * the picker's interpolated position during replay (driven by setReplayTime).
 */
export class PickerRouteLayer {
  private group:        THREE.Group;
  private bounds:       WarehouseBounds;
  private mapX:         DatasetXMapper;
  private tubes:        THREE.Mesh[]   = [];
  private headMeshes:   THREE.Mesh[]   = [];
  private storedRoutes: RouteWaypoint[][] = [];

  constructor(scene: THREE.Object3D, layout?: WarehouseLayout) {
    this.group        = new THREE.Group();
    this.group.name   = "picker_routes";
    this.bounds       = getWarehouseBounds();
    // Waypoints arrive in raw dataset coordinates; map them onto the same
    // stylised drawing layout RackLayer uses, or routes cluster in a corner.
    this.mapX         = buildDatasetToDrawingX(
      layout?.zones ?? [],
      layout?.racks ?? [],
    );
    scene.add(this.group);
  }

  /**
   * Reconstruct a rectilinear (Manhattan) path between consecutive logged
   * waypoints. The simulator only records event endpoints (depart / arrive /
   * pick / blocked / resume) — not the corridor nodes in between — so a naive
   * straight line cuts diagonally through racks and across zones.
   *
   * The warehouse has narrow aisles (horizontal, constant y) joined by three
   * vertical corridors (LC / CC / RC). For each hop that changes BOTH x and y
   * we insert two corridor points: walk the current aisle to the corridor
   * that minimises total x-travel, walk the corridor to the target aisle's y,
   * then walk into the target aisle. sim_time_s is interpolated by Manhattan
   * distance so head-sphere replay follows the same legal path.
   */
  private reconstructPath(waypoints: RouteWaypoint[]): RouteWaypoint[] {
    const sorted = [...waypoints].sort((a, b) => a.order - b.order);
    const out: RouteWaypoint[] = [];

    for (let i = 0; i < sorted.length; i++) {
      const wp = sorted[i];
      if (i === 0) { out.push(wp); continue; }
      const prev = sorted[i - 1];

      const dx = Math.abs(wp.x_cm - prev.x_cm);
      const dy = Math.abs(wp.y_cm - prev.y_cm);

      // Same aisle (or pure corridor move, or repeated event at same spot):
      // the straight segment is already legal.
      if (dx < 1 || dy < 1) { out.push(wp); continue; }

      // Pick the corridor minimising aisle travel on both ends.
      let corridorX = CORRIDOR_X_CM[0];
      let best = Infinity;
      for (const cx of CORRIDOR_X_CM) {
        const cost = Math.abs(prev.x_cm - cx) + Math.abs(wp.x_cm - cx);
        if (cost < best) { best = cost; corridorX = cx; }
      }

      const d1 = Math.abs(prev.x_cm - corridorX); // aisle out
      const d2 = dy;                              // corridor
      const total = d1 + d2 + Math.abs(wp.x_cm - corridorX) || 1;
      const t0 = prev.sim_time_s;
      const dt = wp.sim_time_s - prev.sim_time_s;

      // Inserted points inherit the destination event_type so segment
      // colouring (keyed on destination) is unchanged.
      out.push({
        ...wp,
        x_cm: corridorX, y_cm: prev.y_cm, z_cm: 0,
        sim_time_s: t0 + dt * (d1 / total),
        order: wp.order - 0.67,
      });
      out.push({
        ...wp,
        x_cm: corridorX, y_cm: wp.y_cm, z_cm: 0,
        sim_time_s: t0 + dt * ((d1 + d2) / total),
        order: wp.order - 0.33,
      });
      out.push(wp);
    }
    return out;
  }

  loadRoutes(routes: RouteWaypoint[][]): void {
    this.clearAll();
    // Store the reconstructed paths so replay heads follow corridors too.
    this.storedRoutes = routes.map((wps) =>
      wps && wps.length >= 2 ? this.reconstructPath(wps) : wps,
    );

    const headGeo = new THREE.SphereGeometry(HEAD_RADIUS_CM * SCALE_FACTOR, 12, 12);

    this.storedRoutes.forEach((waypoints, opIndex) => {
      // ── Head sphere (one per operator) ──────────────────────────────────
      const headMat = new THREE.MeshPhongMaterial({
        color:             0xffffff,
        emissive:          new THREE.Color(0xffffff),
        emissiveIntensity: 0.8,
      });
      const head = new THREE.Mesh(headGeo, headMat);
      head.visible = false;
      head.name    = `picker_head_${opIndex}`;
      this.headMeshes.push(head);
      this.group.add(head);

      if (!waypoints || waypoints.length < 2) return;

      const sorted = [...waypoints].sort((a, b) => a.order - b.order);
      const heightOffset = (opIndex % 5) * 3;

      let chunkPoints: THREE.Vector3[] = [this.toWorld(sorted[0], heightOffset)];
      let chunkColor  = EVENT_COLORS[sorted[1].event_type];

      for (let i = 1; i < sorted.length; i++) {
        const color = EVENT_COLORS[sorted[i].event_type];
        const point = this.toWorld(sorted[i], heightOffset);
        if (color !== chunkColor) {
          chunkPoints.push(point);
          this.addTube(chunkPoints, chunkColor);
          chunkPoints = [point];
          chunkColor  = color;
        } else {
          chunkPoints.push(point);
        }
      }
      if (chunkPoints.length >= 2) this.addTube(chunkPoints, chunkColor);
    });
  }

  /**
   * Move each operator's head sphere to the interpolated position for
   * the given simulation time.  Call this whenever replayT changes.
   */
  setReplayTime(simTimeS: number): void {
    this.storedRoutes.forEach((waypoints, opIndex) => {
      const head = this.headMeshes[opIndex];
      if (!head) return;

      if (!waypoints || waypoints.length === 0) {
        head.visible = false;
        return;
      }

      const sorted = [...waypoints].sort((a, b) => a.order - b.order);
      const first  = sorted[0];
      const last   = sorted[sorted.length - 1];

      if (simTimeS < first.sim_time_s || simTimeS > last.sim_time_s) {
        head.visible = false;
        return;
      }

      // Binary search for bracket
      let lo = 0, hi = sorted.length - 2;
      while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (sorted[mid + 1].sim_time_s < simTimeS) lo = mid + 1;
        else hi = mid;
      }
      const wpA = sorted[lo];
      const wpB = sorted[lo + 1];

      const span = wpB.sim_time_s - wpA.sim_time_s;
      const t    = span > 0 ? Math.min(1, (simTimeS - wpA.sim_time_s) / span) : 0;

      const heightOffset = (opIndex % 5) * 3;
      const posA = this.toWorld(wpA, heightOffset);
      const posB = this.toWorld(wpB, heightOffset);

      head.position.lerpVectors(posA, posB, t);
      head.visible = true;

      // Colour the head by the current segment's event_type
      const col = EVENT_COLORS[wpB.event_type];
      const mat = head.material as THREE.MeshPhongMaterial;
      mat.color.setHex(col);
      mat.emissive.setHex(col);
    });
  }

  private toWorld(wp: RouteWaypoint, heightOffsetCm: number): THREE.Vector3 {
    const pos = convertApiToWorld(this.mapX(wp.x_cm), wp.y_cm, this.bounds);
    // Routes render on the floor — wp.z_cm (shelf height) is data-only.
    // heightOffsetCm only de-conflicts overlapping operator tubes.
    const y   = (BASE_HEIGHT_CM + heightOffsetCm) * SCALE_FACTOR;
    return new THREE.Vector3(pos.x, y, pos.z);
  }

  private addTube(points: THREE.Vector3[], color: number): void {
    if (points.length < 2) return;

    // Exact straight segments — no Catmull-Rom smoothing, which overshoots
    // at right-angle corridor turns and cuts corners through racks.
    const path = new THREE.CurvePath<THREE.Vector3>();
    for (let i = 0; i < points.length - 1; i++) {
      if (points[i].distanceToSquared(points[i + 1]) < 1e-10) continue;
      path.add(new THREE.LineCurve3(points[i], points[i + 1]));
    }
    if (path.curves.length === 0) return;

    // Dense sampling so right-angle corners land on a sample point and are
    // not visually short-cut by the tube triangulation.
    const geometry = new THREE.TubeGeometry(
      path,
      Math.max(path.curves.length * 8, 16),
      TUBE_RADIUS_CM * SCALE_FACTOR,
      5,
      false,
    );
    const material = new THREE.MeshLambertMaterial({
      color,
      transparent: true,
      opacity:     TUBE_OPACITY,
    });
    const mesh = new THREE.Mesh(geometry, material);
    this.tubes.push(mesh);
    this.group.add(mesh);
  }

  private clearAll(): void {
    for (const tube of this.tubes) {
      this.group.remove(tube);
      tube.geometry.dispose();
      (tube.material as THREE.Material).dispose();
    }
    this.tubes = [];

    for (const head of this.headMeshes) {
      this.group.remove(head);
      head.geometry.dispose();
      (head.material as THREE.Material).dispose();
    }
    this.headMeshes   = [];
    this.storedRoutes = [];
  }

  setVisible(v: boolean): void { this.group.visible = v; }

  dispose(): void {
    this.clearAll();
    this.group.parent?.remove(this.group);
  }
}
