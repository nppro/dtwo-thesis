import * as THREE from "three";
import type { WarehouseLayout } from "../../../types/warehouse";
import {
  DRAWING_AISLE_GAP_UNITS,
  DRAWING_WIDTH_UNITS,
  SCALE_FACTOR,
  getWarehouseBounds,
  type WarehouseBounds,
} from "./SceneCoordinates";

const WALL_HEIGHT = 150 * SCALE_FACTOR;
const WALL_THICKNESS = 8 * SCALE_FACTOR;
const PRIMARY_DOOR_WIDTH = 144 * SCALE_FACTOR;
const SERVICE_DOOR_WIDTH = 47 * SCALE_FACTOR;
const DOOR_HEIGHT = 110 * SCALE_FACTOR;

interface DoorOpening {
  centerX: number;
  width: number;
  label: string;
  color: number;
}

function makeGridTexture(): THREE.CanvasTexture {
  const size = 512;
  const canvas = document.createElement("canvas");
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext("2d")!;

  ctx.fillStyle = "#d8d5cf";
  ctx.fillRect(0, 0, size, size);
  ctx.strokeStyle = "rgba(55, 65, 81, 0.22)";
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(0, 0);
  ctx.lineTo(size, 0);
  ctx.moveTo(0, 0);
  ctx.lineTo(0, size);
  ctx.stroke();

  const texture = new THREE.CanvasTexture(canvas);
  texture.wrapS = THREE.RepeatWrapping;
  texture.wrapT = THREE.RepeatWrapping;
  texture.anisotropy = 4;
  return texture;
}

function addBox(
  group: THREE.Group,
  name: string,
  size: [number, number, number],
  position: [number, number, number],
  material: THREE.Material,
): THREE.Mesh {
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(...size), material);
  mesh.name = name;
  mesh.position.set(...position);
  mesh.castShadow = false;
  mesh.receiveShadow = true;
  group.add(mesh);
  return mesh;
}

export class WarehouseShellLayer {
  private group: THREE.Group;
  private bounds: WarehouseBounds;

  constructor(scene: THREE.Object3D) {
    this.group = new THREE.Group();
    this.group.name = "warehouse_shell";
    this.bounds = getWarehouseBounds();

    this.addConcreteFloor();
    this.addPerimeterWalls();

    scene.add(this.group);
  }

  private addConcreteFloor(): void {
    const { width, depth } = this.bounds;
    const texture = makeGridTexture();
    texture.repeat.set(
      DRAWING_WIDTH_UNITS / DRAWING_AISLE_GAP_UNITS,
      depth / DRAWING_AISLE_GAP_UNITS,
    );

    const material = new THREE.MeshLambertMaterial({
      map: texture,
      color: 0xf3f0e9,
    });

    addBox(
      this.group,
      "concrete_floor",
      [width * SCALE_FACTOR, 2 * SCALE_FACTOR, depth * SCALE_FACTOR],
      [0, -1 * SCALE_FACTOR, 0],
      material,
    );
  }

  private addPerimeterWalls(): void {
    const halfWidth = (this.bounds.width * SCALE_FACTOR) / 2;
    const halfDepth = (this.bounds.depth * SCALE_FACTOR) / 2;

    const wallMaterial = new THREE.MeshLambertMaterial({
      color: 0x9ca3af,
      transparent: true,
      opacity: 0.34,
      depthWrite: false,
    });
    const frameMaterial = new THREE.MeshLambertMaterial({
      color: 0x1f2937,
      transparent: true,
      opacity: 0.82,
    });

    const wallZ_Height = WALL_HEIGHT / 2;

    // North Wall (Tường phía trên)
    addBox(
      this.group,
      "north_wall",
      [DRAWING_WIDTH_UNITS * SCALE_FACTOR, WALL_HEIGHT, WALL_THICKNESS],
      [0, wallZ_Height, halfDepth + WALL_THICKNESS / 2],
      wallMaterial,
    );

    // West Wall (Tường bên trái)
    addBox(
      this.group,
      "west_wall",
      [WALL_THICKNESS, WALL_HEIGHT, this.bounds.depth * SCALE_FACTOR],
      [-halfWidth - WALL_THICKNESS / 2, wallZ_Height, 0],
      wallMaterial,
    );

    // East Wall (Tường bên phải)
    addBox(
      this.group,
      "east_wall",
      [WALL_THICKNESS, WALL_HEIGHT, this.bounds.depth * SCALE_FACTOR],
      [halfWidth + WALL_THICKNESS / 2, wallZ_Height, 0],
      wallMaterial,
    );

    const doors: DoorOpening[] = [
      {
        centerX: -halfWidth + 600 * SCALE_FACTOR, // Cách tường phía Tây 600
        width: PRIMARY_DOOR_WIDTH,
        label: "primary_door",
        color: 0x2563eb,
      },
      {
        centerX: halfWidth - 200 * SCALE_FACTOR, // Cách tường phía Đông 200
        width: SERVICE_DOOR_WIDTH,
        label: "service_door",
        color: 0xf59e0b,
      },
    ];

    this.addSouthWallWithDoorOpenings(doors, wallMaterial, frameMaterial);
  }

  private addSouthWallWithDoorOpenings(
    doors: DoorOpening[],
    wallMaterial: THREE.Material,
    frameMaterial: THREE.Material,
  ): void {
    // 1. Xác định vị trí Z của bức tường phía Nam (mép dưới cùng của kho)
    // Vì sàn căn giữa tại 0, mép dưới sẽ là -halfDepth
    const halfWidth = (this.bounds.width * SCALE_FACTOR) / 2;
    const halfDepth = (this.bounds.depth * SCALE_FACTOR) / 2;
    const wallZ = -halfDepth - WALL_THICKNESS / 2;

    // 2. Sắp xếp cửa từ trái sang phải (từ âm đến dương)
    const sortedDoors = [...doors].sort((a, b) => a.centerX - b.centerX);

    let cursor = -halfWidth;

    for (const door of sortedDoors) {
      const left = door.centerX - door.width / 2;
      const right = door.centerX + door.width / 2;
      if (left > cursor) {
        this.addSouthWallSegment(cursor, left, wallZ, wallMaterial);
      }
      this.addDoorHeaderAndFrame(door, wallZ, frameMaterial);
      cursor = Math.max(cursor, right);
    }

    if (cursor < halfWidth) {
      this.addSouthWallSegment(cursor, halfWidth, wallZ, wallMaterial);
    }
  }

  private addSouthWallSegment(
    xStart: number,
    xEnd: number,
    y: number,
    material: THREE.Material,
  ): void {
    const width = xEnd - xStart;
    if (width <= 0) return;
    addBox(
      this.group,
      "south_wall_segment",
      [width, WALL_HEIGHT, WALL_THICKNESS],
      [(xStart + xEnd) / 2, WALL_HEIGHT / 2, y],
      material,
    );
  }

  private addDoorHeaderAndFrame(
    door: DoorOpening,
    y: number,
    frameMaterial: THREE.Material,
  ): void {
    const left = door.centerX - door.width / 2;
    const right = door.centerX + door.width / 2;
    const postWidth = 6 * SCALE_FACTOR;
    const frameDepth = WALL_THICKNESS * 1.8;
    const headerHeight = WALL_HEIGHT - DOOR_HEIGHT;

    addBox(
      this.group,
      `${door.label}_left_frame`,
      [postWidth, DOOR_HEIGHT, frameDepth],
      [left, DOOR_HEIGHT / 2, y],
      frameMaterial,
    );
    addBox(
      this.group,
      `${door.label}_right_frame`,
      [postWidth, DOOR_HEIGHT, frameDepth],
      [right, DOOR_HEIGHT / 2, y],
      frameMaterial,
    );
    addBox(
      this.group,
      `${door.label}_header`,
      [door.width + postWidth * 2, headerHeight, frameDepth],
      [door.centerX, DOOR_HEIGHT + headerHeight / 2, y],
      frameMaterial,
    );

    const thresholdMaterial = new THREE.MeshLambertMaterial({
      color: door.color,
      transparent: true,
      opacity: 0.78,
    });
    addBox(
      this.group,
      `${door.label}_threshold_marker`,
      [door.width, 3, frameDepth * 1.3],
      [door.centerX, 1.5, y],
      thresholdMaterial,
    );
  }
}
