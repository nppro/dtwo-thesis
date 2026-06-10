import * as THREE from "three";
import type { WarehouseLayout } from "../../../types/warehouse";
import {
  convertApiToWorld,
  getWarehouseBounds,
  SCALE_FACTOR,
} from "./SceneCoordinates";

export class ZoneLayer {
  constructor(scene: THREE.Object3D, layout: WarehouseLayout) {
    console.log("Rendering zones", layout.zones);
    for (const zone of layout.zones) {
      const w = (zone.x_max_cm - zone.x_min_cm) * SCALE_FACTOR;
      const d = (zone.y_max_cm - zone.y_min_cm) * SCALE_FACTOR;
      const color = new THREE.Color(zone.display_color);
      const pos = convertApiToWorld(
        zone.x_min_cm + (zone.x_max_cm - zone.x_min_cm) / 2,
        zone.y_min_cm + (zone.y_max_cm - zone.y_min_cm) / 2,
        getWarehouseBounds(),
      );

      const slab = new THREE.Mesh(
        new THREE.BoxGeometry(w, 15 * SCALE_FACTOR, d),
        new THREE.MeshLambertMaterial({
          color,
          transparent: true,
          opacity: 0.06,
        }),
      );
      slab.position.set(pos.x, 7.5 * SCALE_FACTOR, pos.z);
      scene.add(slab);

      const edges = new THREE.LineSegments(
        new THREE.EdgesGeometry(slab.geometry),
        new THREE.LineBasicMaterial({
          color,
          transparent: true,
          opacity: 0.22,
        }),
      );
      edges.position.copy(slab.position);
      scene.add(edges);
    }
  }
}
