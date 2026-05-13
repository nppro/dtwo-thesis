import * as THREE from "three";
import { warehouseApi } from "../../../services/modules/WarehouseApiService";
import {
  convertApiToWorld,
  getWarehouseBounds,
  RACK_WIDTH_X,
  SCALE_FACTOR,
} from "./SceneCoordinates";
import { WarehouseLayout } from "../../../types/warehouse";

// Physical constants for storage cell geometry
const LEVEL_HEIGHT_CM = 60; // Khoảng cách giữa các đợt kệ (cm)
const CELL_HEIGHT_CM = 25; // Chiều cao thực tế của hộp/ô (cm)
const CELL_DEPTH_CM = 28;

type OnCellSelectFn = (label: string, rackId: string) => void;

const MOCK_INVENTORY = [
  // Hàng nằm ở mặt trước (A-24) - Tầng 1
  {
    rack_id: "rack_A-24_B-23_y0_left",
    slot_index: 0,
    z_level: 1,
    sku: "SKU-A24-01",
    status: "stored",
    isFront: true,
    cell_label: "A-24-11",
  },
  {
    rack_id: "rack_A-24_B-23_y0_left",
    slot_index: 1,
    z_level: 1,
    sku: "SKU-A24-01",
    status: "stored",
    isFront: true,
    cell_label: "A-24-11",
  },
  {
    rack_id: "rack_A-24_B-23_y0_left",
    slot_index: 2,
    z_level: 1,
    sku: "SKU-A24-01",
    status: "stored",
    isFront: true,
    cell_label: "A-24-11",
  },
  {
    rack_id: "rack_A-24_B-23_y0_left",
    slot_index: 3,
    z_level: 1,
    sku: "SKU-A24-01",
    status: "stored",
    isFront: true,
    cell_label: "A-24-11",
  },
  {
    rack_id: "rack_A-24_B-23_y0_left",
    slot_index: 4,
    z_level: 1,
    sku: "SKU-A24-01",
    status: "stored",
    isFront: true,
    cell_label: "A-24-11",
  },
  {
    rack_id: "rack_A-24_B-23_y0_left",
    slot_index: 5,
    z_level: 1,
    sku: "SKU-A24-01",
    status: "stored",
    isFront: true,
    cell_label: "A-24-11",
  },
  {
    rack_id: "rack_A-24_B-23_y0_left",
    slot_index: 6,
    z_level: 1,
    sku: "SKU-A24-01",
    status: "stored",
    isFront: true,
    cell_label: "A-24-11",
  },
  {
    rack_id: "rack_A-24_B-23_y0_left",
    slot_index: 7,
    z_level: 1,
    sku: "SKU-A24-01",
    status: "stored",
    isFront: true,
    cell_label: "A-24-11",
  },
  {
    rack_id: "rack_A-24_B-23_y0_left",
    slot_index: 8,
    z_level: 1,
    sku: "SKU-A24-01",
    status: "stored",
    isFront: true,
    cell_label: "A-24-11",
  },
  {
    rack_id: "rack_A-24_B-23_y0_left",
    slot_index: 9,
    z_level: 1,
    sku: "SKU-A24-01",
    status: "stored",
    isFront: true,
    cell_label: "A-24-11",
  },
  {
    rack_id: "rack_A-24_B-23_y0_left",
    slot_index: 10,
    z_level: 1,
    sku: "SKU-A24-01",
    status: "stored",
    isFront: true,
    cell_label: "A-24-11",
  },
  {
    rack_id: "rack_A-24_B-23_y0_left",
    slot_index: 11,
    z_level: 1,
    sku: "SKU-A24-01",
    status: "stored",
    isFront: true,
    cell_label: "A-24-11",
  },
  {
    rack_id: "rack_A-24_B-23_y0_left",
    slot_index: 12,
    z_level: 1,
    sku: "SKU-A24-01",
    status: "stored",
    isFront: true,
    cell_label: "A-24-11",
  },
  {
    rack_id: "rack_A-24_B-23_y0_left",
    slot_index: 13,
    z_level: 1,
    sku: "SKU-A24-01",
    status: "stored",
    isFront: true,
    cell_label: "A-24-11",
  },
  {
    rack_id: "rack_A-24_B-23_y0_left",
    slot_index: 14,
    z_level: 1,
    sku: "SKU-A24-01",
    status: "stored",
    isFront: true,
    cell_label: "A-24-11",
  },
  {
    rack_id: "rack_A-24_B-23_y0_left",
    slot_index: 15,
    z_level: 1,
    sku: "SKU-A24-01",
    status: "stored",
    isFront: true,
    cell_label: "A-24-11",
  },
  {
    rack_id: "rack_A-24_B-23_y0_left",
    slot_index: 16,
    z_level: 1,
    sku: "SKU-A24-01",
    status: "stored",
    isFront: true,
    cell_label: "A-24-11",
  },

  {
    rack_id: "rack_A-24_B-23_y0_left",
    slot_index: 17,
    z_level: 1,
    sku: "SKU-A24-01",
    status: "stored",
    isFront: true,
    cell_label: "A-24-11",
  },
  {
    rack_id: "rack_A-24_B-23_y0_left",
    slot_index: 0,
    z_level: 1,
    sku: "SKU-A24-02",
    status: "stored",
    isFront: false,
    cell_label: "B-23-11",
  },

  // Hàng nằm ở tầng 3 (Ô rộng - Spanning unit)
  // Theo prompt, z=3,4 là 1 ô rộng chiếm trọn 32cm chiều ngang
  {
    rack_id: "rack_A-24_B-23_y0_left",
    slot_index: 0,
    z_level: 2,
    sku: "SKU-A24-WIDE",
    status: "stored",
    isFront: false,
    cell_label: "A-24-11",
  },

  // Hàng ở một kệ khác để test độ phủ
  {
    rack_id: "rack_M-10_N-09_y1138_right",
    slot_index: 5,
    z_level: 2,
    sku: "SKU-C24-05",
    status: "stored",
    isFront: true,
    cell_label: "M-10-11",
  },
  {
    rack_id: "rack_M-10_N-09_y1138_right",
    slot_index: 2,
    z_level: 2,
    sku: "SKU-C24-05",
    status: "picking",
    isFront: false,
    cell_label: "N-10-11",
  },
];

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

  /**
   * Lấp đầy hàng hóa giả lập vào các kệ đã render
   * @param rackGroups Map chứa các Group kệ từ RackLayer
   */
  public fillMockInventory(rackGroups: Map<string, THREE.Group>): void {
    console.log(rackGroups);
    // Các hằng số vật lý dựa trên thực tế bạn đã đo đạc
    const CELL_W = 48 * SCALE_FACTOR; // Chiều rộng 1 ô hàng
    const RACK_FULL_W = 882 * SCALE_FACTOR; // Tổng chiều dài dãy kệ (X)
    const LEVEL_H = 100 * SCALE_FACTOR; // Khoảng cách tầng kệ (Y)

    MOCK_INVENTORY.forEach((item) => {
      const rackGroup = rackGroups.get(item.rack_id);
      if (!rackGroup) return;

      // 1. Xác định hình học: Tầng 3,4 là ô rộng
      const isWide = item.z_level >= 3;
      const boxW = isWide ? 32 * SCALE_FACTOR : CELL_W - 4 * SCALE_FACTOR;

      const geometry = new THREE.BoxGeometry(
        boxW,
        25 * SCALE_FACTOR, // Chiều cao thùng hàng
        28 * SCALE_FACTOR, // Độ sâu thùng hàng
      );

      // 2. Xác định màu sắc theo trạng thái
      const colorMap: Record<string, number> = {
        stored: 0xba8b4a, // Nâu carton
        picking: 0x3b82f6, // Xanh dương (đang lấy)
        reserved: 0xf59e0b, // Vàng cam (đã đặt)
      };

      // Tính toán màu dựa trên trạng thái
      let baseColor = colorMap[item.status] || 0xba8b4a;
      const colorObj = new THREE.Color(baseColor);

      if (!item.isFront) {
        // Nếu là mặt sau, làm màu tối đi 30% để tạo cảm giác "nằm phía sau"
        colorObj.multiplyScalar(0.7);
      }

      const material = new THREE.MeshStandardMaterial({
        color: colorObj,
        roughness: 0.8,
      });

      const box = new THREE.Mesh(geometry, material);

      // 3. Tính toán tọa độ Local (Gốc là tâm của RackGroup)
      // X: Chạy dọc theo chiều dài kệ
      const localX = -(RACK_FULL_W / 2) + item.slot_index * CELL_W + CELL_W / 2;

      // Y: Chiều cao tầng kệ (z_level * 100cm)
      const heightOffset = (item.z_level - 1) * LEVEL_H;
      const heightExtra = item.z_level > 1 ? 0 : 12.5 * SCALE_FACTOR;
      const localY = heightOffset + heightExtra;
      // Z: Luôn ở giữa tâm của Rack (vị trí 0 trong local space của rack_id)
      const offsetZ = (RACK_WIDTH_X * SCALE_FACTOR) / 4; // = 8cm tính từ tâm
      const localZ = item.isFront ? -offsetZ : offsetZ;

      box.position.set(localX, localY, localZ);

      // Lưu thông tin vào userData để Raycast sau này
      box.userData = {
        sku: item.sku,
        rackId: item.rack_id,
        label: `${item.rack_id}-L${item.z_level}-S${item.slot_index}`,
      };

      // QUAN TRỌNG: Gắn box làm con của rackGroup
      rackGroup.add(box);
    });
  }
}
