import { BaseService } from "../api/BaseService";
import type {
  WarehouseLayout,
  CongestionSnapshot,
  SimulationRun,
  RunMetrics,
  RouteWaypoint,
  StorageLocationResult,
  InventorySnapshotResponse,
} from "../../types/warehouse";

class WarehouseApiService extends BaseService {
  private static instance: WarehouseApiService | null = null;

  private constructor() {
    // Base path matches the API prefix — empty string delegates to apiBaseUrl
    super("");
  }

  public static getInstance(): WarehouseApiService {
    if (!WarehouseApiService.instance) {
      WarehouseApiService.instance = new WarehouseApiService();
    }
    return WarehouseApiService.instance;
  }

  async getLayout(layoutVersion = "Z1.0"): Promise<WarehouseLayout> {
    const { data } = await this.get<WarehouseLayout>(
      `/warehouse/layout?layout=${layoutVersion}`,
    );
    return data;
  }

  async getCongestionLive(runUuid: string): Promise<CongestionSnapshot> {
    const { data } = await this.get<CongestionSnapshot>(
      `/warehouse/congestion/live?run_uuid=${runUuid}`,
    );
    return data;
  }

  async getSimulationRuns(limit = 20): Promise<SimulationRun[]> {
    const { data } = await this.get<{ runs: SimulationRun[] }>(
      `/simulation/runs?limit=${limit}&status=all`,
    );
    return data.runs;
  }

  async getRunMetrics(runUuid: string): Promise<RunMetrics> {
    const { data } = await this.get<RunMetrics>(
      `/simulation/runs/${runUuid}/metrics`,
    );
    return data;
  }

  async getPickerRoute(
    runUuid: string,
    operatorId: number,
  ): Promise<RouteWaypoint[]> {
    const { data } = await this.get<{
      operator_id: number;
      waypoints: RouteWaypoint[];
    }>(`/warehouse/routes/${runUuid}/${operatorId}`);
    return data.waypoints;
  }

  async searchStorageLocations(
    search?: string,
    rackId?: string,
  ): Promise<StorageLocationResult[]> {
    const params = new URLSearchParams();
    if (search) params.set("search", search);
    if (rackId) params.set("rack_id", rackId);
    const { data } = await this.get<{ results: StorageLocationResult[] }>(
      `/warehouse/storage_locations?${params}`,
    );
    return data.results;
  }

  async getInventorySnapshot(
    storageType?: string,
    scenarioIndex?: number,
    rackId?: string,
  ): Promise<InventorySnapshotResponse> {
    const params = new URLSearchParams();
    if (storageType !== undefined) params.set("storage_type", storageType);
    if (scenarioIndex !== undefined)
      params.set("scenario_index", String(scenarioIndex));
    if (rackId !== undefined) params.set("rack_id", rackId);
    const { data } = await this.get<InventorySnapshotResponse>(
      `/warehouse/inventory?${params}`,
    );
    return data;
  }
}

export const warehouseApi = WarehouseApiService.getInstance();
