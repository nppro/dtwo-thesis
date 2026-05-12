import * as THREE from "three";
import type { WarehouseLayout } from "../../../types/warehouse";
import {
  convertApiToWorld,
  SCALE_FACTOR,
  getWarehouseBounds,
  WarehouseBounds,
  Z_OFFSET_CM,
  DRAWING_RACK_WIDTH_UNITS,
  DRAWING_RACK_FULL_WIDTH,
} from "./SceneCoordinates";

const COLORS: Record<string, number> = {
  LC: 0x1e3a5f,
  CC: 0x1e2a4f,
  RC: 0x3f1a0a,
};

const AISLE_WIDTH = 200;

export class CorridorLayer {
  constructor(
    scene: THREE.Object3D,
    layout: WarehouseLayout,
    debugMode = false,
  ) {
    const bounds = getWarehouseBounds();

    // Floor strip for each corridor
    for (const cor of layout.corridors) {
      // Length of the corridor might be hard-code
      const corridorLength = cor.y_end_cm - cor.y_start_cm; // in centimeters
      let extraRackOffset = 0;

      if (cor.label === "CC") {
        extraRackOffset = DRAWING_RACK_FULL_WIDTH;
      } else if (cor.label === "RC") {
        extraRackOffset = DRAWING_RACK_FULL_WIDTH * 2 - 154;
      } else if (cor.label === "LC") {
        extraRackOffset = AISLE_WIDTH;
      }

      console.log(
        "Corridor",
        cor.label,
        "x",
        cor.x_cm,
        "extraRackOffset",
        extraRackOffset,
      );

      const midPos = convertApiToWorld(
        cor.x_cm + extraRackOffset,
        (cor.y_start_cm + cor.y_end_cm) / 2,
        bounds,
      );

      const mesh = new THREE.Mesh(
        new THREE.PlaneGeometry(
          AISLE_WIDTH * SCALE_FACTOR,
          corridorLength * SCALE_FACTOR,
        ),
        new THREE.MeshLambertMaterial({
          color: COLORS[cor.label] ?? 0x1e2a4f,
          transparent: true,
          opacity: 0.45,
        }),
      );
      mesh.rotation.x = -Math.PI / 2;
      mesh.position.set(midPos.x, 0.1 * SCALE_FACTOR, midPos.z);
      scene.add(mesh);
    }
  }
}
