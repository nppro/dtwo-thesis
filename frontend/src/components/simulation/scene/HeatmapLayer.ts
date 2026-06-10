import * as THREE from "three";
import type {
  WarehouseLayout,
  AisleSegmentCongestion,
} from "../../../types/warehouse";
import {
  convertApiToWorld,
  getWarehouseBounds,
  SCALE_FACTOR,
  DRAWING_RACK_FULL_WIDTH,
  WarehouseBounds,
} from "./SceneCoordinates";
import { stagingScatter } from "./PickerRouteLayer";

const HEAT_COLORS = {
  low: new THREE.Color(0x22d3a0),
  medium: new THREE.Color(0xfbbf24),
  high: new THREE.Color(0xef4444),
};

const HEAT_OPACITY = { low: 0.15, medium: 0.35, high: 0.6 };

interface PickerDot {
  mesh: THREE.Mesh;
  segmentLabel: string;
  occupancy: number;
  blockingProb: number;
}

export class HeatmapLayer {
  private group: THREE.Group;
  private planes: Map<string, THREE.Mesh> = new Map(); // segment_label → plane
  private dotPool: PickerDot[] = [];
  private bounds: WarehouseBounds;
  // Staging rect in RENDERED drawing-space cm (matches RackLayer placement),
  // not raw API cm — racks are repositioned by calculateRackPositionByZone().
  private stagingRectCm = { xMin: 1361, xMax: 2241, yMin: 0, yMax: 540 };

  constructor(scene: THREE.Object3D, layout: WarehouseLayout) {
    this.group = new THREE.Group();
    this.group.name = "heatmap";

    this.bounds = getWarehouseBounds();

    // Create planes for both front and back faces of each rack pair
    for (const rack of layout.racks) {
      const faces: Array<[string, string, number]> = [
        ["front", rack.front_label, rack.y_front_cm],
        ["back", rack.back_label, rack.y_back_cm],
      ];
      for (const [, segLabel, y] of faces) {
        const pos = convertApiToWorld(rack.x_center_cm, y, this.bounds);
        const plane = new THREE.Mesh(
          new THREE.PlaneGeometry(
            rack.x_span_cm * SCALE_FACTOR,
            16 * SCALE_FACTOR,
          ),
          new THREE.MeshLambertMaterial({
            transparent: true,
            opacity: 0,
            color: HEAT_COLORS.low,
            depthWrite: false,
          }),
        );
        plane.rotation.x = -Math.PI / 2;
        plane.position.set(pos.x, 2 * SCALE_FACTOR, pos.z);
        plane.visible = false;
        this.planes.set(segLabel, plane);
        this.group.add(plane);
      }
    }

    // Pre-allocate 60 picker dot spheres
    const dotGeo = new THREE.SphereGeometry(10 * SCALE_FACTOR, 8, 8);
    for (let i = 0; i < 60; i++) {
      const m = new THREE.Mesh(
        dotGeo,
        new THREE.MeshPhongMaterial({
          color: 0x22d3a0,
          emissive: new THREE.Color(0x22d3a0),
          emissiveIntensity: 0.5,
        }),
      );
      m.visible = false;
      m.name = "picker_dot";
      this.dotPool.push({
        mesh: m,
        segmentLabel: "",
        occupancy: 0,
        blockingProb: 0,
      });
      this.group.add(m);
    }

    // Mirror of RackLayer.calculateRackPositionByZone("right_lower"):
    // rendered x centre = x_min + x_max/2 + DRAWING_RACK_FULL_WIDTH + 154.
    // Upper y band comes from the staging zone → visually the right-upper
    // open floor, beside the left_upper rack block.
    const rightLower = layout.zones.find((z) => z.zone_key === "right_lower");
    const staging = layout.zones.find((z) => z.zone_key === "staging");
    if (rightLower) {
      const xCentre =
        rightLower.x_min_cm +
        rightLower.x_max_cm / 2 +
        DRAWING_RACK_FULL_WIDTH +
        154;
      this.stagingRectCm = {
        xMin: xCentre - DRAWING_RACK_FULL_WIDTH / 2,
        xMax: xCentre + DRAWING_RACK_FULL_WIDTH / 2,
        yMin: staging?.y_min_cm ?? 0,
        yMax: staging?.y_max_cm ?? 540,
      };
    }

    scene.add(this.group);

    // Pickers rest in the staging area until the first congestion update
    this.showStagingIdle();
  }

  /**
   * Pre-wave idle state: all pickers wait in the staging area before the
   * wave releases. Scatters `count` dots deterministically inside the
   * RENDERED staging rect (right-upper open floor, computed in the
   * constructor to match RackLayer's drawing-space rack placement) so dots
   * are visible — not at origin, not hidden — when no congestion data exists.
   */
  showStagingIdle(count = 22): void {
    this.planes.forEach((p) => {
      p.visible = false;
    });
    const { xMin, xMax, yMin, yMax } = this.stagingRectCm;
    const margin = 20; // cm — keep dots off the zone edges
    this.dotPool.forEach((d, i) => {
      if (i >= count) {
        d.mesh.visible = false;
        return;
      }
      const rawX =
        xMin + margin + stagingScatter(i + 1) * (xMax - xMin - 2 * margin);
      const rawY =
        yMin + margin + stagingScatter(i + 101) * (yMax - yMin - 2 * margin);
      const pos = convertApiToWorld(rawX, rawY, this.bounds);
      d.mesh.visible = true;
      d.mesh.position.set(pos.x, 40 * SCALE_FACTOR, pos.z);
      d.segmentLabel = "STAGING";
      d.occupancy = count;
      d.blockingProb = 0;
      const mat = d.mesh.material as THREE.MeshPhongMaterial;
      mat.color.setHex(0x22d3a0);
      mat.emissive.setHex(0x22d3a0);
    });
  }

  update(segments: AisleSegmentCongestion[], _t: number): void {
    // No data yet → all pickers are still waiting in staging
    if (segments.length === 0) {
      this.showStagingIdle();
      return;
    }

    // Reset dots
    this.dotPool.forEach((d) => {
      d.mesh.visible = false;
    });
    let dotIdx = 0;

    // Reset all planes
    this.planes.forEach((p) => {
      p.visible = false;
    });

    for (const seg of segments) {
      const plane = this.planes.get(seg.segment_label);
      if (plane) {
        if (seg.occupancy > 0 || seg.heat_level !== "low") {
          plane.visible = true;
          const mat = plane.material as THREE.MeshLambertMaterial;
          mat.color.copy(HEAT_COLORS[seg.heat_level]);
          mat.opacity = HEAT_OPACITY[seg.heat_level];
        }
      }

      // Picker dots
      for (
        let i = 0;
        i < seg.occupancy && dotIdx < this.dotPool.length;
        i++, dotIdx++
      ) {
        const dot = this.dotPool[dotIdx];
        dot.mesh.visible = true;
        dot.segmentLabel = seg.segment_label;
        dot.occupancy = seg.occupancy;
        dot.blockingProb = seg.blocking_probability;
        const rawX =
          seg.x_start_cm + Math.random() * (seg.x_end_cm - seg.x_start_cm);
        const rawZ = seg.y_start_cm + (Math.random() - 0.5) * 6;
        const dotPos = convertApiToWorld(rawX, rawZ, this.bounds);
        dot.mesh.position.set(dotPos.x, 40 * SCALE_FACTOR, dotPos.z);
        const col = seg.was_blocked
          ? 0xf87171
          : seg.blocking_probability > 0.5
            ? 0xfbbf24
            : 0x22d3a0;
        const mat = dot.mesh.material as THREE.MeshPhongMaterial;
        mat.color.setHex(col);
        mat.emissive.setHex(col);
      }
    }
  }

  tick(t: number): void {
    // Bob picker dots + pulse high segments
    this.dotPool.forEach((d, i) => {
      if (d.mesh.visible) {
        d.mesh.position.y =
          40 * SCALE_FACTOR + Math.sin(t * 2 + i) * (8 * SCALE_FACTOR);
      }
    });
    this.planes.forEach((p) => {
      if (p.visible) {
        const mat = p.material as THREE.MeshLambertMaterial;
        if (mat.opacity > 0.4) {
          mat.opacity = HEAT_OPACITY.high + Math.sin(t * 1.5) * 0.05;
        }
      }
    });
  }

  raycastPicker(
    ray: THREE.Raycaster,
  ): { segmentLabel: string; occupancy: number; blockingProb: number } | null {
    const hits = ray.intersectObjects(this.dotPool.map((d) => d.mesh));
    if (!hits.length) return null;
    const dot = this.dotPool.find((d) => d.mesh === hits[0].object);
    return dot
      ? {
          segmentLabel: dot.segmentLabel,
          occupancy: dot.occupancy,
          blockingProb: dot.blockingProb,
        }
      : null;
  }

  setVisible(v: boolean): void {
    this.group.visible = v;
  }
}
