import { BaseService } from "../api/BaseService";
import type {
  ShelfCellApi,
  WarehouseCell,
  WarehouseCellStatus,
  WarehouseCellsResponse,
  WarehouseLevelCellsResponse,
} from "../../types/warehouse";

export interface WarehouseCoordinate {
  readonly x: number;
  readonly y: number;
  readonly z: number;
}

export interface WarehouseZone {
  readonly id: string;
  readonly name: string;
  readonly type: "storage" | "loading" | "picking" | "restricted";
  readonly origin: WarehouseCoordinate;
  readonly dimensions: WarehouseCoordinate;
}

export interface WarehouseRack {
  readonly id: string;
  readonly zoneId: string;
  readonly label: string;
  readonly position: WarehouseCoordinate;
  readonly rotationY: number;
  readonly levels: number;
}

export interface WarehouseLayout {
  readonly id: string;
  readonly name: string;
  readonly zones: readonly WarehouseZone[];
  readonly racks: readonly WarehouseRack[];
  readonly updatedAt: string;
}

class WarehouseService extends BaseService {
  private static instance: WarehouseService | null = null;

  private constructor() {
    super("warehouse");
  }

  public static getInstance(): WarehouseService {
    if (!WarehouseService.instance) {
      WarehouseService.instance = new WarehouseService();
    }

    return WarehouseService.instance;
  }

  public async getLayoutData(id: string): Promise<WarehouseLayout> {
    const response = await this.get<WarehouseLayout>(
      `/layouts/${encodeURIComponent(id)}`,
    );

    return response.data;
  }

  public async getWarehouseCells(): Promise<WarehouseCellsResponse> {
    const response = await this.get<WarehouseCellsResponse>("/cells");
    return response.data;
  }

  public async getWarehouseCellsByLevel(
    zLevel: number,
  ): Promise<WarehouseLevelCellsResponse> {
    const response = await this.get<WarehouseLevelCellsResponse>(
      `/cells/${zLevel}`,
    );

    return response.data;
  }

  /**
   * Backend contract note:
   * GET /warehouse/cells/{id} currently resolves `{id}` as `z_level` (1-4),
   * not a persisted single-cell primary key. The dashboard uses derived IDs in
   * the form `z{level}-{index}` so a single cell can still be selected safely.
   */
  public async getWarehouseCell(id: string): Promise<WarehouseCell> {
    const { zLevel, index } = this.parseCellId(id);
    const response = await this.get<WarehouseLevelCellsResponse>(
      `/cells/${zLevel}`,
    );
    const levelData = response.data;
    const cell = levelData.cells[index];

    if (!cell) {
      throw new Error(`No warehouse cells returned for id=${id}`);
    }

    return this.toWarehouseCell({
      cell,
      zLevel: levelData.z_level,
      shelfHeightCm: levelData.meta.shelf_height_cm,
      levelBaseHeightCm:
        levelData.meta.level_heights_cm[String(levelData.z_level)] ?? 0,
      index,
      status: "empty",
      occupancy: 0,
    });
  }

  public toWarehouseCell({
    cell,
    zLevel,
    shelfHeightCm,
    levelBaseHeightCm = 0,
    index,
    status = "empty",
    occupancy = 0,
  }: {
    cell: ShelfCellApi;
    zLevel: number;
    shelfHeightCm: number;
    levelBaseHeightCm?: number;
    index: number;
    status?: WarehouseCellStatus;
    occupancy?: number;
  }): WarehouseCell {
    const width = Math.abs(cell.x2 - cell.x1);
    const depth = Math.abs(cell.y2 - cell.y1);

    return {
      id: `z${zLevel}-${index}`,
      zLevel,
      position: {
        x: cell.x1 + width / 2,
        y: levelBaseHeightCm + shelfHeightCm / 2,
        z: cell.y1 + depth / 2,
      },
      dimensions: {
        width,
        depth,
        height: shelfHeightCm,
      },
      status,
      occupancy,
      source: cell,
    };
  }

  private parseCellId(id: string): { zLevel: number; index: number } {
    const derivedIdMatch = /^z([1-4])-(\d+)$/.exec(id);

    if (derivedIdMatch) {
      return {
        zLevel: Number(derivedIdMatch[1]),
        index: Number(derivedIdMatch[2]),
      };
    }

    const zLevel = Number(id);

    if (Number.isInteger(zLevel) && zLevel >= 1 && zLevel <= 4) {
      return { zLevel, index: 0 };
    }

    throw new Error(
      `Invalid warehouse cell id "${id}". Expected "z{level}-{index}" or z_level 1-4.`,
    );
  }
}

export const warehouseService = WarehouseService.getInstance();
