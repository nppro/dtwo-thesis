import * as THREE from "three";
import { warehouseApi } from "../../../services/modules/WarehouseApiService";
import {
  convertApiToWorld,
  getWarehouseBounds,
  DRAWING_RACK_FULL_WIDTH,
  RACK_WIDTH_X,
  SCALE_FACTOR,
} from "./SceneCoordinates";
import type {
  WarehouseLayout,
  InventoryItem,
  StorageLocationResult,
} from "../../../types/warehouse";

const CELL_HEIGHT_CM = 25;
const CELL_DEPTH_CM = 28;

const STATUS_COLORS: Record<string, number> = {
  stored: 0xba8b4a,
  picking: 0x3b82f6,
  reserved: 0xf59e0b,
};
const EMPTY_COLOR = 0x1e293b;
const BACK_DIMMER = 0.7;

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

  private rackBuckets: Map<string, InstancedBucket[]> = new Map();
  private pendingMaterialise: Map<string, Promise<void>> = new Map();
  private allBuckets: InstancedBucket[] = [];

  // label → inventory item, populated by loadInventory / refreshRackInventory
  private inventoryByLabel: Map<string, InventoryItem> = new Map();

  // Cargo box meshes attached to rack groups (fillInventory output)
  private inventoryBoxes: THREE.Mesh[] = [];

  constructor(scene: THREE.Object3D, onSelect: OnCellSelectFn) {
    this.scene = scene;
    this.onSelect = onSelect;
  }

  /** Load full inventory snapshot on page load. */
  loadInventory(items: readonly InventoryItem[]): void {
    for (const item of items) this.inventoryByLabel.set(item.cell_id, item);
    // Recolor any racks that already materialised before data arrived
    for (const [, buckets] of this.rackBuckets)
      this.applyInventoryColors(buckets);
  }

  /**
   * Render cargo boxes as children of rack groups.
   * Fetches storage-location coordinates for every rack that has inventory,
   * then positions one box per occupied slot in rack-local space.
   * Call after loadInventory() resolves.
   */
  async fillInventory(rackGroups: Map<string, THREE.Group>): Promise<void> {
    if (this.inventoryByLabel.size === 0) return;

    const rackIds = [
      ...new Set(
        [...this.inventoryByLabel.values()]
          .map((i) => i.rack_id)
          .filter((id): id is string => !!id),
      ),
    ];

    const locsByLabel = new Map<string, StorageLocationResult>();
    // await Promise.all(
    //   rackIds.map((rackId) =>
    //     warehouseApi.searchStorageLocations(undefined, rackId).then((locs) => {
    //       for (const loc of locs) locsByLabel.set(loc.label, loc);
    //     }),
    //   ),
    // );

    this.renderInventoryBoxes(rackGroups, locsByLabel);
  }

  private renderInventoryBoxes(
    rackGroups: Map<string, THREE.Group>,
    locsByLabel: Map<string, StorageLocationResult>,
  ): void {
    // RACK_FULL_W must equal DRAWING_RACK_FULL_WIDTH so boxes align with the
    // rack frame drawn by RackLayer (both use the same constant).
    const RACK_FULL_W = DRAWING_RACK_FULL_WIDTH * SCALE_FACTOR;
    const offsetZ = (RACK_WIDTH_X / 4) * SCALE_FACTOR;

    // Shelf spacing: 4 levels within RACK_HEIGHT_Y (400 cm).
    // z_level is 1-based so (z_level - 1) gives 0 for the bottom shelf.
    const RACK_HEIGHT_Y = 360;
    const LEVEL_H = (RACK_HEIGHT_Y / 4) * SCALE_FACTOR; // 65 cm per level

    // Pre-compute slot count per (rack_id, is_front) face.
    //
    // Confirmed slot counts per rack face (from inventory_cells + Storage_Location.csv):
    //   Left block  z=1, z=2 → 18 slots (6 aisles × 3 sub-columns)
    //   Right block z=1, z=2 → 15 slots (5 aisles × 3 sub-columns)
    //   Both blocks z=3, z=4 →  6 slots (1 sub-column per aisle, subset of z=1/z=2)
    //
    // nSlots = max(slot_index)+1, driven by z=1/z=2 rows which occupy all positions.
    // z=3/z=4 items land at their correct physical columns within the same grid.
    const slotCounts = new Map<string, number>();
    for (const item of this.inventoryByLabel.values()) {
      if (!item.rack_id) continue;
      const key = `${item.rack_id}|${item.is_front}`;
      const cur = slotCounts.get(key) ?? 0;
      slotCounts.set(key, Math.max(cur, item.slot_index + 1));
    }

    for (const [label, item] of this.inventoryByLabel) {
      if (!item.rack_id) continue;
      const rackGroup = rackGroups.get(item.rack_id);
      if (!rackGroup) continue;

      const key = `${item.rack_id}|${item.is_front}`;
      const nSlots = slotCounts.get(key) ?? 18;

      console.log(item);

      const CELL_W = RACK_FULL_W / nSlots;

      // Box fills 85 % of the slot width — leaves a visible gap between boxes.
      // Previously used magic values 44 cm (normal) and 132 cm (wide=3 sub-cols),
      // but 132 cm >> actual slot width and caused the observed overflow.
      const boxW = item.z_level >= 3 ? CELL_W * 0.85 * 3 : CELL_W * 0.85;

      // slot_index: 0-based physical column within (rack_id, is_front), ordered
      // by x_cm. Provided by the API via DENSE_RANK() window function.
      // Do NOT use scenario_index here — it encodes which CSV simulation scenario,
      // not a physical column position.
      const localX = -(RACK_FULL_W / 2) + item.slot_index * CELL_W + CELL_W / 2;
      // const localX = -(RACK_FULL_W / 2) + (item.slot_index * 46) / 2;

      // Y: shelf height. z_level is 1-based; subtract 1 so ground shelf sits at y=0.
      const localY =
        (item.z_level - 1) * LEVEL_H + (CELL_HEIGHT_CM / 2) * SCALE_FACTOR;

      const localZ = item.is_front ? -offsetZ : offsetZ;

      const geometry = new THREE.BoxGeometry(
        boxW,
        CELL_HEIGHT_CM * SCALE_FACTOR,
        CELL_DEPTH_CM * SCALE_FACTOR,
      );
      const color = new THREE.Color(STATUS_COLORS[item.status] ?? EMPTY_COLOR);
      if (!item.is_front) color.multiplyScalar(BACK_DIMMER);
      const material = new THREE.MeshStandardMaterial({
        color,
        roughness: 0.8,
      });

      const box = new THREE.Mesh(geometry, material);
      box.position.set(localX, localY, localZ);
      box.userData = {
        sku: item.sku,
        rackId: item.rack_id,
        label: item.cell_id,
        status: item.status,
      };

      rackGroup.add(box);
      this.inventoryBoxes.push(box);
    }
  }

  /** Patch one rack's inventory after a pick event, then recolor. */
  refreshRackInventory(items: readonly InventoryItem[]): void {
    const rackId = items[0]?.rack_id;
    if (!rackId) return;
    for (const item of items) this.inventoryByLabel.set(item.cell_id, item);
    const buckets = this.rackBuckets.get(rackId);
    if (buckets) this.applyInventoryColors(buckets);
  }

  private applyInventoryColors(buckets: InstancedBucket[]): void {
    const emptyColor = new THREE.Color(EMPTY_COLOR);
    for (const bucket of buckets) {
      bucket.data.forEach((d, i) => {
        const item = this.inventoryByLabel.get(d.label);
        if (!item) {
          bucket.mesh.setColorAt(i, emptyColor);
        } else {
          const base = new THREE.Color(
            STATUS_COLORS[item.status] ?? EMPTY_COLOR,
          );
          if (!item.is_front) base.multiplyScalar(BACK_DIMMER);
          bucket.mesh.setColorAt(i, base);
        }
      });
      if (bucket.mesh.instanceColor)
        bucket.mesh.instanceColor.needsUpdate = true;
    }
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
    _layout: WarehouseLayout,
  ): Promise<void> {
    const bounds = getWarehouseBounds();
    const results = await warehouseApi.searchStorageLocations(
      undefined,
      rackId,
    );
    if (this.rackBuckets.has(rackId)) return;

    const byWidth = new Map<number, typeof results>();
    for (const loc of results) {
      const w = loc.slot_width_cm ?? 16;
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
        color: EMPTY_COLOR,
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
    this.applyInventoryColors(buckets);
  }

  highlight(label: string): void {
    const amber = new THREE.Color(0xfbbf24);
    const defaultColor = new THREE.Color(EMPTY_COLOR);

    for (const bucket of this.allBuckets) {
      bucket.data.forEach((_, i) => bucket.mesh.setColorAt(i, defaultColor));
      if (bucket.mesh.instanceColor)
        bucket.mesh.instanceColor.needsUpdate = true;
    }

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

  tickLOD(_camera: THREE.Camera): void {}

  dispose(): void {
    for (const box of this.inventoryBoxes) {
      box.geometry.dispose();
      const mat = box.material;
      if (Array.isArray(mat)) mat.forEach((m) => m.dispose());
      else mat.dispose();
      box.parent?.remove(box);
    }
    this.inventoryBoxes = [];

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
    this.inventoryByLabel.clear();
  }
}
