import * as THREE from "three";
import type {
  WarehouseLayout,
  RackDescriptor,
  ZoneDescriptor,
} from "../../../types/warehouse";
import {
  DRAWING_AISLE_GAP_UNITS,
  DRAWING_RACK_FULL_WIDTH,
  DRAWING_RACK_WIDTH_UNITS,
  SCALE_FACTOR,
  WarehouseBounds,
  convertApiToWorld,
  getWarehouseBounds,
} from "./SceneCoordinates";

const ZONE_COLORS: Record<string, number> = {
  left_upper: 0x1e3a5f,
  left_lower: 0x2d1b69,
  right_lower: 0x78350f,
  staging: 0x064e3b,
};

const SMALL_CELL_WIDTH = 47.5;
const CELL_DEPTH = 28;
const CELL_HEIGHT = 60;

// CHIỀU NGANG THẬT: 882cm (8.82m)
const RACK_WIDTH_X = 56; // Độ dày kệ (cm) -> Giúp mở rộng lối đi
const RACK_HEIGHT_Y = 260; // Chiều cao (cm)
const RACK_LENGTH_Z = 880; // Chiều dài dãy kệ (cm)

const AISLE_WIDTH = 200;

export interface WarehouseCellApiData {
  id: string;
  type: "large" | "small";
  x_cm?: number;
  y_cm?: number;
  x?: number;
  y?: number;
  zone_key?: string;
}

// ---------------------------------------------------------------------------
// RackLayer
// ---------------------------------------------------------------------------
export class RackLayer {
  private meshes: Map<string, THREE.InstancedMesh> = new Map();
  private hitboxes: THREE.Mesh[] = [];
  private dynamicCellGroup: THREE.Group = new THREE.Group();
  private defaultCellLeftX = 0;
  private defaultCellRightX = 0;
  private defaultCellStartY = 0;
  private hoverZoneKey: string | null = null;

  private layout: WarehouseLayout;

  /**
   * rack_id → { zoneKey, index, rack }
   * Used by highlightByY() and getMeshes().
   */
  public rackIndexMap: Map<
    string,
    { zoneKey: string; index: number; rack: RackDescriptor }
  > = new Map();

  constructor(scene: THREE.Object3D, layout: WarehouseLayout) {
    this.layout = layout;
    const bounds = getWarehouseBounds();

    this.dynamicCellGroup.name = "api_dynamic_cells";
    scene.add(this.dynamicCellGroup);

    const racks = layout.racks;

    const byZone = new Map<string, RackDescriptor[]>();
    for (const rack of racks) {
      const zk = rack.zone_key || "left_upper";
      if (!byZone.has(zk)) byZone.set(zk, []);
      byZone.get(zk)!.push(rack);
    }

    for (const [zk, zRacks] of byZone) {
      const zoneGroup = new THREE.Group();
      zoneGroup.name = `zone_${zk}`;

      zRacks.forEach((rack, i) => {
        const rackModel = this.createSingleDetailedRackV4(rack);

        const pos = this.calculateRackPositionByZone(
          rack.zone_key || "left_upper",
          rack.y_center_cm,
        );

        rackModel.position.set(pos.x, 0, pos.z);

        // Gán thông tin định danh
        rackModel.name = `rack_${rack.rack_id}`;
        rackModel.userData = {
          rackId: rack.rack_id,
          zoneKey: zk,
          rack: rack,
        };

        // Thêm vào Group của Zone hoặc trực tiếp vào Scene
        zoneGroup.add(rackModel);

        // Vẫn cần Hitbox riêng cho từng kệ để hỗ trợ Raycast (Click chuột)
        this.addHitbox(scene, rack, zk, bounds, pos);

        // Lưu vào Map để có thể truy xuất/highlight sau này
        this.rackIndexMap.set(rack.rack_id, { zoneKey: zk, index: i, rack });
      });

      scene.add(zoneGroup);
    }

    // OLD
    // const dummy = new THREE.Object3D();

    // for (const [zk, zRacks] of byZone) {
    //   const geo = new THREE.BoxGeometry(1, 1, 1); // unit box — scaled per instance
    //   const mat = new THREE.MeshLambertMaterial({
    //     color: ZONE_COLORS[zk] ?? 0x1e3a5f,
    //   });
    //   const mesh = new THREE.InstancedMesh(geo, mat, zRacks.length);
    //   mesh.castShadow = true;
    //   mesh.receiveShadow = true;
    //   mesh.name = `racks_${zk}`;
    //   mesh.userData["zoneKey"] = zk;
    //   mesh.userData["racks"] = zRacks;

    //   zRacks.forEach((rack, i) => {
    //     const pos = this.calculateRackPositionByZone(
    //       rack.zone_key || "left_upper",
    //       rack.y_center_cm,
    //     );

    //     dummy.scale.set(
    //       DRAWING_RACK_FULL_WIDTH * SCALE_FACTOR,
    //       RACK_HEIGHT_Y * SCALE_FACTOR,
    //       RACK_WIDTH_X * SCALE_FACTOR,
    //     );

    //     dummy.position.set(pos.x, (RACK_HEIGHT_Y / 2) * SCALE_FACTOR, pos.z);
    //     dummy.updateMatrix();
    //     mesh.setMatrixAt(i, dummy.matrix);
    //     this.rackIndexMap.set(rack.rack_id, { zoneKey: zk, index: i, rack });
    //     this.addHitbox(scene, rack, zk, bounds);
    //   });

    //   mesh.instanceMatrix.needsUpdate = true;
    //   scene.add(mesh);
    //   this.meshes.set(zk, mesh);
    // }
  }

  // populateWarehouse(apiData: WarehouseCellApiData[]): void {
  //   const bounds = getWarehouseBounds();
  //   this.dynamicCellGroup.clear();
  //   const material = new THREE.MeshStandardMaterial({
  //     color: 0x64748b,
  //     roughness: 0.7,
  //     metalness: 0.05,
  //   });

  //   apiData.forEach((cell, index) => {
  //     const cellWidthZ =
  //       cell.type === "large" ? DRAWING_RACK_WIDTH_UNITS : SMALL_CELL_WIDTH;

  //     const cellPos = convertApiToWorld(cell.x_cm ?? 0, cell.y_cm ?? 0, bounds);

  //     const x =
  //       cell.x_cm ??
  //       cell.x ??
  //       (index % 2 === 0 ? this.defaultCellLeftX : this.defaultCellRightX);
  //     const y =
  //       cell.y_cm ??
  //       cell.y ??
  //       this.defaultCellStartY + Math.floor(index / 2) * (CELL_DEPTH + 12);

  //     // ĐỒNG BỘ TRỤC VỚI RACK:
  //     // X = Độ dày (56), Z = Chiều ngang ô (144.5 hoặc 47.5)
  //     const geometry = new THREE.BoxGeometry(
  //       RACK_WIDTH_X * SCALE_FACTOR, // X: 56cm
  //       RACK_HEIGHT_Y * SCALE_FACTOR, // Y: 260cm
  //       cellWidthZ * SCALE_FACTOR, // Z: 144.5cm hoặc 47.5cm
  //     );

  //     const mesh = new THREE.Mesh(geometry, material);
  //     // Áp dụng cùng logic adjustedX như ở Rack để chúng đè khớp lên nhau
  //     const aisleOffset = (154 / 2 + 56 / 2) * SCALE_FACTOR;
  //     const adjustedX =
  //       cellPos.x < 0 ? cellPos.x - aisleOffset : cellPos.x + aisleOffset;

  //     mesh.position.set(
  //       adjustedX,
  //       (RACK_HEIGHT_Y / 2) * SCALE_FACTOR,
  //       cellPos.z,
  //     );
  //     mesh.name = "api_cell";
  //     mesh.userData = {
  //       id: cell.id,
  //       type: cell.type,
  //       zoneKey: cell.zone_key,
  //     };
  //     this.dynamicCellGroup.add(mesh);
  //   });
  // }

  // private addHitbox(
  //   scene: THREE.Object3D,
  //   rack: RackDescriptor,
  //   zoneKey: string,
  //   bounds: WarehouseBounds,
  // ): void {
  //   const geometry = new THREE.BoxGeometry(
  //     (rack.x_span_cm + 24) * SCALE_FACTOR,
  //     (rack.height_cm + 40) * SCALE_FACTOR,
  //     (rack.depth_cm + 36) * SCALE_FACTOR,
  //   );
  //   const material = new THREE.MeshBasicMaterial({
  //     transparent: true,
  //     opacity: 0,
  //     depthWrite: false,
  //   });
  //   const hitbox = new THREE.Mesh(geometry, material);
  //   hitbox.name = "rack_hitbox";
  //   const hPos = convertApiToWorld(rack.x_center_cm, rack.y_center_cm, bounds);
  //   hitbox.position.set(hPos.x, (rack.height_cm / 2) * SCALE_FACTOR, hPos.z);
  //   hitbox.userData = {
  //     rackId: rack.rack_id,
  //     frontLabel: rack.front_label,
  //     backLabel: rack.back_label,
  //     zoneKey,
  //     rack,
  //     interactionTarget: true,
  //   };
  //   hitbox.visible = true;
  //   scene.add(hitbox);
  //   this.hitboxes.push(hitbox);
  // }

  private addHitbox(
    scene: THREE.Object3D,
    rack: RackDescriptor,
    zoneKey: string,
    bounds: WarehouseBounds,
    pos: { x: number; y: number; z: number }, // Truyền vị trí đã tính toán vào để đồng bộ
  ): void {
    // Hitbox nên lớn hơn kích thước thực một chút để dễ click
    const geometry = new THREE.BoxGeometry(
      (DRAWING_RACK_FULL_WIDTH + 10) * SCALE_FACTOR,
      (RACK_HEIGHT_Y + 10) * SCALE_FACTOR,
      (RACK_WIDTH_X + 10) * SCALE_FACTOR,
    );

    const material = new THREE.MeshBasicMaterial({
      transparent: true,
      opacity: 0, // Tàng hình
      depthWrite: false,
    });

    const hitbox = new THREE.Mesh(geometry, material);
    hitbox.name = "rack_hitbox";

    // Đặt vị trí khớp hoàn toàn với rackModel
    hitbox.position.set(pos.x, (RACK_HEIGHT_Y / 2) * SCALE_FACTOR, pos.z);

    hitbox.userData = {
      rackId: rack.rack_id,
      frontLabel: rack.front_label,
      backLabel: rack.back_label,
      zoneKey,
      rack,
      interactionTarget: true,
    };

    scene.add(hitbox);
    this.hitboxes.push(hitbox);
  }

  /**
   * Highlight all rack rows adjacent to an access-point waypoint (amber) for
   * 3 seconds, then restore zone colours.
   *
   * @param yFront  y_cm of the front rack face (= rack_rows_below_y from waypoint)
   * @param yBack   y_cm of the back rack face  (= rack_rows_above_y from waypoint)
   */
  highlightByY(yFront: number, yBack: number): void {
    const amber = new THREE.Color(0xfbbf24);
    for (const [, { zoneKey, index, rack }] of this.rackIndexMap) {
      // Match either face of the rack pair
      if (
        rack.y_front_cm === yFront ||
        rack.y_front_cm === yBack ||
        rack.y_back_cm === yFront ||
        rack.y_back_cm === yBack
      ) {
        const mesh = this.meshes.get(zoneKey)!;
        mesh.setColorAt(index, amber);
        if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
      }
    }
    setTimeout(() => this.resetColors(), 3000);
  }

  private resetColors(): void {
    for (const [zk, mesh] of this.meshes) {
      const color = new THREE.Color(ZONE_COLORS[zk] ?? 0x1e3a5f);
      const racks = mesh.userData["racks"] as RackDescriptor[];
      racks.forEach((_, i) => mesh.setColorAt(i, color));
      if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
    }
  }

  getMeshes(): THREE.InstancedMesh[] {
    return [...this.meshes.values()];
  }

  raycast(ray: THREE.Raycaster): {
    rackId: string;
    label: string;
    zoneKey: string;
    rack: RackDescriptor;
  } | null {
    const hits = ray.intersectObjects(this.hitboxes, false);
    if (!hits.length) return null;
    const ud = hits[0].object.userData;
    return {
      rackId: ud["rackId"] as string,
      label: ud["frontLabel"] as string,
      zoneKey: ud["zoneKey"] as string,
      rack: ud["rack"] as RackDescriptor,
    };
  }

  setHoveredZone(zoneKey: string | null): void {
    if (this.hoverZoneKey === zoneKey) return;
    this.hoverZoneKey = zoneKey;
    this.resetColors();
    if (!zoneKey) return;

    const mesh = this.meshes.get(zoneKey);
    if (!mesh) return;
    const color = new THREE.Color(0x38bdf8);
    const racks = mesh.userData["racks"] as RackDescriptor[];
    racks.forEach((_, i) => mesh.setColorAt(i, color));
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
  }

  dispose(): void {
    for (const mesh of this.meshes.values()) {
      mesh.geometry.dispose();
      const material = mesh.material;
      if (Array.isArray(material)) material.forEach((m) => m.dispose());
      else material.dispose();
      mesh.parent?.remove(mesh);
    }
    for (const hitbox of this.hitboxes) {
      hitbox.geometry.dispose();
      const material = hitbox.material;
      if (Array.isArray(material)) material.forEach((m) => m.dispose());
      else material.dispose();
      hitbox.parent?.remove(hitbox);
    }
    this.dynamicCellGroup.clear();
    this.hitboxes = [];
    this.meshes.clear();
    this.rackIndexMap.clear();
  }

  private calculateRackPositionByZone(zoneKey: string, y_cm: number) {
    const zoneByKey: { [key: string]: ZoneDescriptor } = {};
    for (let zone of this.layout.zones) {
      zoneByKey[zone.zone_key] = zone;
    }

    let extraRackOffsetWidth = 0;

    switch (zoneKey) {
      case "left_upper":
      case "left_lower":
        extraRackOffsetWidth = AISLE_WIDTH * 2.5;
        break;
      case "right_lower":
        extraRackOffsetWidth = DRAWING_RACK_FULL_WIDTH + 154;
        break;
      default:
        break;
    }

    return convertApiToWorld(
      zoneByKey[zoneKey].x_min_cm +
        zoneByKey[zoneKey].x_max_cm / 2 +
        extraRackOffsetWidth,
      y_cm,
      getWarehouseBounds(),
    );
  }

  private createSingleDetailedRack(
    rack: RackDescriptor,
    color: number = 0x71717a,
  ): THREE.Group {
    const rackGroup = new THREE.Group();

    const shelfMaterial = new THREE.MeshPhysicalMaterial({
      color: 0x555555,
      transparent: true,
      opacity: 0.4, // Chỉ hiển thị mờ mờ
      metalness: 0.5,
      roughness: 0.3,
      depthWrite: true,
    });

    const frameMaterial = new THREE.MeshStandardMaterial({
      color: 0x334155, // Màu xanh đá (Slate-700) trông sang hơn xám thuần
      metalness: 0.8,
      roughness: 0.2,
    });

    // SỬA LẠI ĐÚNG CÁC CHIỀU:
    // X (Width): Độ dày kệ (mỏng)
    // Y (Height): Chiều cao kệ
    // Z (Length): Chiều dài dãy kệ (dài dọc hành lang)
    const rackW = DRAWING_RACK_FULL_WIDTH * SCALE_FACTOR;
    const rackH = RACK_HEIGHT_Y * SCALE_FACTOR;
    const rackL = RACK_WIDTH_X * SCALE_FACTOR; // Chiều dài phải là Full Width

    const postThick = 2 * SCALE_FACTOR; // Làm mỏng chân trụ cho thanh thoát
    const material = new THREE.MeshLambertMaterial({ color });

    // 1. Vẽ các chân trụ đứng (Vertical Posts)
    const postGeo = new THREE.BoxGeometry(postThick, rackH, postThick);

    // Tạo các cặp chân trụ dọc theo chiều dài dãy kệ (ví dụ: cứ 1.5m một cặp)
    const numPostPairs = Math.max(2, Math.ceil(rack.x_span_cm / 150));
    for (let i = 0; i < numPostPairs; i++) {
      const zPos = -rackL / 2 + i * (rackL / (numPostPairs - 1));

      [-rackW / 2, rackW / 2].forEach((xPos) => {
        const post = new THREE.Mesh(postGeo, material);
        post.position.set(xPos, rackH / 2, zPos);
        rackGroup.add(post);
      });
    }

    // 2. Vẽ các thanh ngang (Beams) CHẠY DỌC THEO CHIỀU DÀI Z
    const numLevels = 4;
    const beamHeight = 3 * SCALE_FACTOR;

    // Thanh giằng dọc (Longitudinal Beams) - Đây là cái tạo nên hình dáng kệ
    const longBeamGeo = new THREE.BoxGeometry(
      2 * SCALE_FACTOR,
      beamHeight,
      rackL,
    );

    for (let i = 0; i < numLevels; i++) {
      const levelY = i * (rackH / (numLevels - 1));

      [-rackW / 2, rackW / 2].forEach((sideX) => {
        const beam = new THREE.Mesh(longBeamGeo, material);
        // Quan trọng: Beam này dài rackL và nằm tại Z=0 để bao phủ toàn bộ chiều dài
        beam.position.set(sideX, levelY, 0);
        rackGroup.add(beam);
      });

      // Vẽ thêm các tấm sàn (Shelves) nếu muốn nhìn thật hơn
      const shelfGeo = new THREE.BoxGeometry(rackW, 1 * SCALE_FACTOR, rackL);
      const shelf = new THREE.Mesh(shelfGeo, material);
      shelf.position.set(0, levelY, 0);
      rackGroup.add(shelf);
    }

    return rackGroup;
  }

  private createSingleDetailedRackV2(
    rack: RackDescriptor,
    color: number = 0x334155,
  ): THREE.Group {
    const rackGroup = new THREE.Group();

    // Đảm bảo lấy đúng các chiều:
    // W là độ dày kệ (X), H là chiều cao (Y), L là chiều dài dãy (Z)
    const rackW = DRAWING_RACK_FULL_WIDTH * SCALE_FACTOR;
    const rackH = RACK_HEIGHT_Y * SCALE_FACTOR;
    const rackL = RACK_WIDTH_X * SCALE_FACTOR;

    const postThick = 2 * SCALE_FACTOR;
    const material = new THREE.MeshStandardMaterial({
      color,
      metalness: 0.6,
      roughness: 0.4,
    });

    // 1. Vẽ các chân trụ dọc theo 2 mép (X = -rackW/2 và X = rackW/2)
    const numPairs = 5;
    const postGeo = new THREE.BoxGeometry(postThick, rackH, postThick);

    for (let i = 0; i < numPairs; i++) {
      const zPos = -rackL / 2 + i * (rackL / (numPairs - 1));

      // CHỈ VẼ TẠI 2 BIÊN X, KHÔNG VẼ Ở GIỮA
      [-rackW / 2, rackW / 2].forEach((xPos) => {
        const post = new THREE.Mesh(postGeo, material);
        post.position.set(xPos, rackH / 2, zPos);
        rackGroup.add(post);
      });
    }

    // 2. Vẽ các thanh giằng dọc (Longitudinal Beams)
    const numLevels = 4;
    const beamHeight = 3 * SCALE_FACTOR;
    // Thanh giằng phải mỏng để không chiếm không gian giữa
    const longBeamGeo = new THREE.BoxGeometry(
      1 * SCALE_FACTOR,
      beamHeight,
      rackL,
    );

    for (let i = 0; i < numLevels; i++) {
      const levelY = i * (rackH / (numLevels - 1));

      [-rackW / 2, rackW / 2].forEach((sideX) => {
        const beam = new THREE.Mesh(longBeamGeo, material);
        beam.position.set(sideX, levelY, 0); // Đặt ở 2 biên X, kéo dài suốt Z
        rackGroup.add(beam);
      });

      // 3. Tấm sàn (Shelves) - Dùng Mesh Physical mờ để nhìn xuyên thấu
      const shelfGeo = new THREE.BoxGeometry(rackW, 0.5 * SCALE_FACTOR, rackL);
      const shelfMat = new THREE.MeshPhysicalMaterial({
        color: 0x64748b,
        transparent: true,
        opacity: 0.25,
      });
      const shelf = new THREE.Mesh(shelfGeo, shelfMat);
      shelf.position.set(0, levelY, 0);
      rackGroup.add(shelf);
    }

    return rackGroup;
  }

  private createSingleDetailedRackV3(
    rack: RackDescriptor,
    color: number = 0x334155,
  ): THREE.Group {
    const rackGroup = new THREE.Group();

    // Đồng bộ theo chiều bạn đã chọn
    const rackW = DRAWING_RACK_FULL_WIDTH * SCALE_FACTOR; // Chiều dài dãy kệ (X)
    const rackH = RACK_HEIGHT_Y * SCALE_FACTOR; // Chiều cao (Y)
    const rackL = RACK_WIDTH_X * SCALE_FACTOR; // Độ dày kệ (Z)

    const postThick = 1.5 * SCALE_FACTOR;
    const beamHeight = 2.0 * SCALE_FACTOR;
    const material = new THREE.MeshStandardMaterial({
      color,
      metalness: 0.5,
      roughness: 0.5,
    });

    // 1. CHỈ VẼ CHÂN TRỤ Ở 2 ĐẦU HỒI (X = -rackW/2 và X = rackW/2)
    const postGeo = new THREE.BoxGeometry(postThick, rackH, postThick);
    const endpoints = [-rackW / 2, rackW / 2];

    endpoints.forEach((xPos) => {
      // Mỗi đầu hồi có 2 chân trụ ở 2 biên của chiều dày Z
      [-rackL / 2, rackL / 2].forEach((zPos) => {
        const post = new THREE.Mesh(postGeo, material);
        post.position.set(xPos, rackH / 2, zPos);
        rackGroup.add(post);
      });

      // Vẽ thêm các thanh giằng ngang ngắn ở 2 đầu hồi để tạo hình khung cửa
      for (let i = 0; i < 4; i++) {
        const levelY = i * (rackH / 3);
        const crossBarGeo = new THREE.BoxGeometry(postThick, beamHeight, rackL);
        const crossBar = new THREE.Mesh(crossBarGeo, material);
        crossBar.position.set(xPos, levelY, 0);
        rackGroup.add(crossBar);
      }
    });

    // 2. VẼ THANH GIẰNG DỌC CHẠY SUỐT CHIỀU DÀI
    // Chỉ giữ lại 2 tầng: Tầng đáy và Tầng đỉnh để tối giản nhất
    const levels = [0, rackH];
    const longBeamGeo = new THREE.BoxGeometry(rackW, beamHeight, postThick);

    levels.forEach((levelY) => {
      [-rackL / 2, rackL / 2].forEach((sideZ) => {
        const beam = new THREE.Mesh(longBeamGeo, material);
        beam.position.set(0, levelY, sideZ);
        rackGroup.add(beam);
      });
    });

    // 3. TẤM SÀN (SHELVES) - Siêu mờ
    const shelfGeo = new THREE.BoxGeometry(rackW, 0.2 * SCALE_FACTOR, rackL);
    const shelfMat = new THREE.MeshPhysicalMaterial({
      color: 0x64748b,
      transparent: true,
      opacity: 0.1,
      depthWrite: false,
    });

    [0, rackH * 0.33, rackH * 0.66, rackH].forEach((y) => {
      const shelf = new THREE.Mesh(shelfGeo, shelfMat);
      shelf.position.set(0, y, 0);
      rackGroup.add(shelf);
    });

    return rackGroup;
  }

  private createSingleDetailedRackV4(
    rack: RackDescriptor,
    color: number = 0x475569, // Chuyển sang tông xám xanh nhạt hơn (Slate-600)
  ): THREE.Group {
    const rackGroup = new THREE.Group();

    const rackW = DRAWING_RACK_FULL_WIDTH * SCALE_FACTOR;
    const rackH = RACK_HEIGHT_Y * SCALE_FACTOR;
    const rackL = RACK_WIDTH_X * SCALE_FACTOR;

    const postThick = 1.0 * SCALE_FACTOR; // Làm cực mảnh
    const beamHeight = 1.5 * SCALE_FACTOR;

    // 1. VẬT LIỆU MỚI: Giảm độ bóng và tăng độ trong suốt cho khung
    const frameMaterial = new THREE.MeshLambertMaterial({
      color: color,
      transparent: true,
      opacity: 0.6, // Làm khung mờ đi để không bị quá "gắt"
    });

    // 2. VẼ CHÂN TRỤ VÀ THANH NGANG ĐẦU HỒI
    const postGeo = new THREE.BoxGeometry(postThick, rackH, postThick);
    const endpoints = [-rackW / 2, rackW / 2];

    endpoints.forEach((xPos) => {
      [-rackL / 2, rackL / 2].forEach((zPos) => {
        const post = new THREE.Mesh(postGeo, frameMaterial);
        post.position.set(xPos, rackH / 2, zPos);
        rackGroup.add(post);
      });

      // Thanh ngang ở đầu hồi cũng làm mỏng đi
      for (let i = 0; i < 4; i++) {
        const levelY = i * (rackH / 3);
        const crossBarGeo = new THREE.BoxGeometry(postThick, beamHeight, rackL);
        const crossBar = new THREE.Mesh(crossBarGeo, frameMaterial);
        crossBar.position.set(xPos, levelY, 0);
        rackGroup.add(crossBar);
      }
    });

    // 3. THANH GIẰNG DỌC (Chỉ giữ lại những đường dẫn hướng mờ)
    const longBeamGeo = new THREE.BoxGeometry(
      rackW,
      0.8 * SCALE_FACTOR,
      postThick,
    );
    [0, rackH].forEach((levelY) => {
      [-rackL / 2, rackL / 2].forEach((sideZ) => {
        const beam = new THREE.Mesh(longBeamGeo, frameMaterial);
        beam.position.set(0, levelY, sideZ);
        rackGroup.add(beam);
      });
    });

    // 4. TẤM SÀN (SHELVES) - Đây sẽ là nơi để hàng nên cần nổi bật hơn khung một chút
    const shelfGeo = new THREE.BoxGeometry(rackW, 0.5 * SCALE_FACTOR, rackL);
    const shelfMat = new THREE.MeshStandardMaterial({
      color: 0xf1f5f9, // Màu trắng xám (Slate-100) để làm nền cho kiện hàng
      transparent: true,
      opacity: 0.15,
      metalness: 0.1,
      roughness: 0.8,
    });

    [0, rackH * 0.33, rackH * 0.66, rackH].forEach((y) => {
      const shelf = new THREE.Mesh(shelfGeo, shelfMat);
      shelf.position.set(0, y, 0);
      rackGroup.add(shelf);
    });

    return rackGroup;
  }

  populateWarehouse(apiData: WarehouseCellApiData[]): void {
    this.dynamicCellGroup.clear();
    const bounds = getWarehouseBounds();

    const boxMaterial = new THREE.MeshStandardMaterial({
      color: 0xd97706, // Màu nâu vàng thùng carton
      roughness: 0.8,
    });

    apiData.forEach((cell) => {
      // Tọa độ kiện hàng từ API
      const cellPos = convertApiToWorld(cell.x_cm ?? 0, cell.y_cm ?? 0, bounds);

      // Kích thước kiện hàng (nhỏ hơn ô kệ một chút)
      const boxGeo = new THREE.BoxGeometry(
        (SMALL_CELL_WIDTH - 5) * SCALE_FACTOR,
        40 * SCALE_FACTOR,
        (CELL_DEPTH - 5) * SCALE_FACTOR,
      );

      const box = new THREE.Mesh(boxGeo, boxMaterial);

      // Tính toán độ cao: Đặt lên tầng 2 chẳng hạn (y_cm từ API có thể dùng làm độ cao)
      const heightY = (cell.y_cm ?? 60) * SCALE_FACTOR;

      box.position.set(cellPos.x, heightY, cellPos.z);
      box.userData = { id: cell.id, type: cell.type };

      this.dynamicCellGroup.add(box);
    });
  }
}
