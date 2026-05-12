import * as THREE from "three";
import type { WarehouseLayout } from "../../../types/warehouse";
import {
  convertApiToWorld,
  convertNavToWorld,
  DRAWING_RACK_FULL_WIDTH,
  getWarehouseBounds,
  SCALE_FACTOR,
} from "./SceneCoordinates";

const COR_COLORS: Record<string, number> = {
  LC: 0x3b82f6,
  CC: 0xe2e8f0,
  RC: 0xf59e0b,
};

const AISLE_WIDTH = 200;

export class AccessPointLayer {
  private group: THREE.Group;
  private spheres: THREE.Mesh[] = [];
  private onClickCb: (label: string, belowY: number, aboveY: number) => void;

  constructor(
    scene: THREE.Object3D,
    layout: WarehouseLayout,
    onClick: (label: string, belowY: number, aboveY: number) => void,
  ) {
    this.onClickCb = onClick;
    this.group = new THREE.Group();
    this.group.name = "access_points";

    for (const wp of layout.waypoints) {
      console.log("Adding access point at", wp.x_cm, "cm,", wp.y_cm, "cm");
      let extraRackOffset = 0;

      if (wp.corridor === "CC") {
        extraRackOffset = DRAWING_RACK_FULL_WIDTH;
      } else if (wp.corridor === "RC") {
        extraRackOffset = DRAWING_RACK_FULL_WIDTH * 2 - 154;
      } else if (wp.corridor === "LC") {
        extraRackOffset = AISLE_WIDTH;
      }

      const pos = convertApiToWorld(
        extraRackOffset + wp.x_cm,
        wp.y_cm,
        getWarehouseBounds(),
      );

      const sphere = new THREE.Mesh(
        new THREE.SphereGeometry(10 * SCALE_FACTOR, 16, 16),
        new THREE.MeshPhongMaterial({
          color: COR_COLORS[wp.corridor] ?? 0xffffff,
          emissive: new THREE.Color(COR_COLORS[wp.corridor] ?? 0xffffff),
          emissiveIntensity: 0.5,
          transparent: true,
          opacity: 0.85,
        }),
      );
      sphere.position.set(pos.x, 30 * SCALE_FACTOR, pos.z);
      sphere.name = "access_point";
      sphere.userData = {
        label: wp.label,
        corridor: wp.corridor,
        belowY: wp.rack_rows_below_y,
        aboveY: wp.rack_rows_above_y,
      };
      this.spheres.push(sphere);
      this.group.add(sphere);
    }

    scene.add(this.group);
  }

  raycast(ray: THREE.Raycaster): boolean {
    const hits = ray.intersectObjects(this.spheres);
    if (!hits.length) return false;
    const ud = hits[0].object.userData;
    this.onClickCb(
      ud["label"] as string,
      ud["belowY"] as number,
      ud["aboveY"] as number,
    );
    return true;
  }

  setVisible(v: boolean): void {
    this.group.visible = v;
  }

  tick(t: number): void {
    // Gentle pulse on emissive intensity
    this.spheres.forEach((s, i) => {
      const mat = s.material as THREE.MeshPhongMaterial;
      mat.emissiveIntensity = 0.25 + Math.sin(t * 1.2 + i * 0.7) * 0.15;
    });
  }
}
