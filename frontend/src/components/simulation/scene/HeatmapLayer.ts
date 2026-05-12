import * as THREE from "three";
import type {
  WarehouseLayout,
  AisleSegmentCongestion,
} from "../../../types/warehouse";
import {
  convertApiToWorld,
  getWarehouseBounds,
  SCALE_FACTOR,
  WarehouseBounds,
} from "./SceneCoordinates";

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

    scene.add(this.group);
  }

  update(segments: AisleSegmentCongestion[], _t: number): void {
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
