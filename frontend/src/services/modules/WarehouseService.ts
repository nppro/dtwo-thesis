import { BaseService } from "../api/BaseService";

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
}

export const warehouseService = WarehouseService.getInstance();
