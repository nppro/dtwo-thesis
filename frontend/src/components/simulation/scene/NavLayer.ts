import * as THREE from "three";
import type { WarehouseLayout } from "../../../types/warehouse";
import {
  convertApiToWorld,
  convertNavToWorld,
  getWarehouseBounds,
  SCALE_FACTOR,
} from "./SceneCoordinates";

export class NavLayer {
  private group: THREE.Group;

  constructor(scene: THREE.Object3D, layout: WarehouseLayout) {
    this.group = new THREE.Group();
    this.group.name = "nav_layer";
    this.group.visible = false; // off by default, toggle with N key

    const COR_COLORS: Record<string, number> = {
      LC: 0x3b82f6,
      CC: 0x94a3b8,
      RC: 0xf59e0b,
    };
    const bounds = getWarehouseBounds();

    // Corridor spines — physical coordinates, use convertApiToWorld
    for (const cor of layout.corridors) {
      const startPos = convertApiToWorld(cor.x_cm, cor.y_start_cm, bounds);
      const endPos = convertApiToWorld(cor.x_cm, cor.y_end_cm, bounds);
      const pts = [
        new THREE.Vector3(startPos.x, 8 * SCALE_FACTOR, startPos.z),
        new THREE.Vector3(endPos.x, 8 * SCALE_FACTOR, endPos.z),
      ];
      const line = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(pts),
        new THREE.LineBasicMaterial({
          color: COR_COLORS[cor.label] ?? 0x94a3b8,
        }),
      );
      this.group.add(line);
    }

    // Cross-aisle branches at each waypoint — nav coordinates, use convertNavToWorld
    for (const wp of layout.waypoints) {
      const nearRacks = layout.racks.filter(
        (r) => Math.abs(r.y_center_cm - wp.y_cm) < 60,
      );
      const leftRacks = nearRacks.filter((r) => r.block === "left");
      const rightRacks = nearRacks.filter((r) => r.block === "right");
      const wpPos = convertNavToWorld(wp.x_cm, wp.y_cm, bounds);

      if (leftRacks.length) {
        const xEnd_m = Math.min(
          ...leftRacks.map(
            (r) =>
              convertApiToWorld(r.x_center_cm - r.x_span_cm / 2, 0, bounds).x,
          ),
        );
        this.addBranch(wpPos.x, xEnd_m, wpPos.z);
      }
      if (rightRacks.length) {
        const xEnd_m = Math.max(
          ...rightRacks.map(
            (r) =>
              convertApiToWorld(r.x_center_cm + r.x_span_cm / 2, 0, bounds).x,
          ),
        );
        this.addBranch(wpPos.x, xEnd_m, wpPos.z);
      }
    }

    scene.add(this.group);
  }

  private addBranch(x1_m: number, x2_m: number, z_m: number): void {
    const pts = [
      new THREE.Vector3(x1_m, 8 * SCALE_FACTOR, z_m),
      new THREE.Vector3(x2_m, 8 * SCALE_FACTOR, z_m),
    ];
    const line = new THREE.Line(
      new THREE.BufferGeometry().setFromPoints(pts),
      new THREE.LineDashedMaterial({
        color: 0x64748b,
        dashSize: 10 * SCALE_FACTOR,
        gapSize: 5 * SCALE_FACTOR,
      }),
    );
    line.computeLineDistances();
    this.group.add(line);
  }

  setVisible(v: boolean): void {
    this.group.visible = v;
  }
  toggle(): void {
    this.group.visible = !this.group.visible;
  }
}
