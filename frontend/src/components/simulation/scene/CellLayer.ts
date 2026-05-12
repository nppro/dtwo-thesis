import * as THREE from "three";
import { warehouseApi } from "../../../services/modules/WarehouseApiService";
import {
  convertApiToWorld,
  getWarehouseBounds,
  SCALE_FACTOR,
} from "./SceneCoordinates";
import { WarehouseLayout } from "../../../types/warehouse";

// Physical constants for storage cell geometry
const LEVEL_HEIGHT_CM = 60; // Khoảng cách giữa các đợt kệ (cm)
const CELL_HEIGHT_CM = 25; // Chiều cao thực tế của hộp/ô (cm)
const CELL_DEPTH_CM = 28;

type OnCellSelectFn = (label: string, rackId: string) => void;

interface CellInstanceData {
  label: string;
  rackId: string;
  z_level: number;
}

interface InstancedBucket {
  mesh: THREE.InstancedMesh;
  data: CellInstanceData[];
}

export class CellLayer {
  private scene: THREE.Object3D;
  private onSelect: OnCellSelectFn;

  // rack_id → list of InstancedMesh buckets (one per unique slot_width_cm)
  private rackBuckets: Map<string, InstancedBucket[]> = new Map();
  private pendingMaterialise: Map<string, Promise<void>> = new Map();

  // Flat list of all buckets for raycasting
  private allBuckets: InstancedBucket[] = [];

  constructor(scene: THREE.Object3D, onSelect: OnCellSelectFn) {
    this.scene = scene;
    this.onSelect = onSelect;
  }

  async materialise(rackId: string, layout: WarehouseLayout): Promise<void> {
    if (this.rackBuckets.has(rackId)) return;
    const pending = this.pendingMaterialise.get(rackId);
    if (pending) return pending;

    const promise = this.materialiseRack(rackId, layout);
    this.pendingMaterialise.set(rackId, promise);
    try {
      await promise;
    } finally {
      this.pendingMaterialise.delete(rackId);
    }
  }

  private async materialiseRack(
    rackId: string,
    layout: WarehouseLayout,
  ): Promise<void> {
    const bounds = getWarehouseBounds();
    const results = await warehouseApi.searchStorageLocations(
      undefined,
      rackId,
    );
    if (this.rackBuckets.has(rackId)) return;

    // Group storage locations by slot_width_cm to form geometry buckets
    const byWidth = new Map<number, typeof results>();
    for (const loc of results) {
      const w = loc.slot_width_cm ?? 16;
      console.log("loc", loc, "w", w);
      if (!byWidth.has(w)) byWidth.set(w, []);
      byWidth.get(w)!.push(loc);
    }

    const buckets: InstancedBucket[] = [];
    const dummy = new THREE.Object3D();

    for (const [slotW, locs] of byWidth) {
      const geo = new THREE.BoxGeometry(
        slotW * SCALE_FACTOR,
        CELL_HEIGHT_CM * SCALE_FACTOR,
        CELL_DEPTH_CM * SCALE_FACTOR,
      );
      const mat = new THREE.MeshLambertMaterial({
        color: 0x1e293b,
        transparent: true,
        opacity: 0.8,
      });
      const iMesh = new THREE.InstancedMesh(geo, mat, locs.length);
      iMesh.name = `cells_${rackId}_w${slotW}`;
      iMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);

      const instanceData: CellInstanceData[] = [];

      locs.forEach((loc, i) => {
        const cellPos = convertApiToWorld(loc.x_cm, loc.y_cm, bounds);
        dummy.position.set(
          cellPos.x,
          (loc.z_level * 60 - CELL_HEIGHT_CM / 2) * SCALE_FACTOR,
          cellPos.z,
        );
        dummy.updateMatrix();
        iMesh.setMatrixAt(i, dummy.matrix);
        instanceData.push({ label: loc.label, rackId, z_level: loc.z_level });
      });

      iMesh.instanceMatrix.needsUpdate = true;
      this.scene.add(iMesh);

      const bucket: InstancedBucket = { mesh: iMesh, data: instanceData };
      buckets.push(bucket);
      this.allBuckets.push(bucket);
    }

    this.rackBuckets.set(rackId, buckets);
  }

  highlight(label: string): void {
    const amber = new THREE.Color(0xfbbf24);
    const defaultColor = new THREE.Color(0x1e293b);

    // Reset all instances in all materialised buckets
    for (const bucket of this.allBuckets) {
      bucket.data.forEach((_, i) => bucket.mesh.setColorAt(i, defaultColor));
      if (bucket.mesh.instanceColor)
        bucket.mesh.instanceColor.needsUpdate = true;
    }

    // Find and highlight the target
    for (const bucket of this.allBuckets) {
      const idx = bucket.data.findIndex((d) => d.label === label);
      if (idx !== -1) {
        bucket.mesh.setColorAt(idx, amber);
        if (bucket.mesh.instanceColor)
          bucket.mesh.instanceColor.needsUpdate = true;
        this.onSelect(label, bucket.data[idx].rackId);
        return;
      }
    }
  }

  raycast(ray: THREE.Raycaster): { label: string; rackId: string } | null {
    for (const bucket of this.allBuckets) {
      const hits = ray.intersectObject(bucket.mesh);
      if (hits.length && hits[0].instanceId !== undefined) {
        const d = bucket.data[hits[0].instanceId];
        return { label: d.label, rackId: d.rackId };
      }
    }
    return null;
  }

  /** Materialise nearby racks as camera gets close (stub — expanded on demand) */
  tickLOD(_camera: THREE.Camera): void {
    // LOD by distance — materialise is called imperatively from SceneManager.highlightCell
  }

  dispose(): void {
    for (const bucket of this.allBuckets) {
      bucket.mesh.geometry.dispose();
      const material = bucket.mesh.material;
      if (Array.isArray(material)) material.forEach((m) => m.dispose());
      else material.dispose();
      bucket.mesh.parent?.remove(bucket.mesh);
    }
    this.pendingMaterialise.clear();
    this.rackBuckets.clear();
    this.allBuckets = [];
  }
}
