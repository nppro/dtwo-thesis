import { BaseService } from "../api/BaseService";
import type {
  WarehouseLayout,
  CongestionSnapshot,
  CongestionReplaySnapshot,
  AggregateSegmentCongestion,
  SimulationRun,
  SimulationRunListResponse,
  DemoRun,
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

  async getCongestionAt(
    runUuid: string,
    t: number,
    windowS = 30,
  ): Promise<CongestionReplaySnapshot> {
    const { data } = await this.get<CongestionReplaySnapshot>(
      `/warehouse/congestion/at?run_uuid=${runUuid}&t=${t}&window_s=${windowS}`,
    );
    return data;
  }

  async getCongestionAggregate(
    runUuid: string,
  ): Promise<{ segments: AggregateSegmentCongestion[] }> {
    const { data } = await this.get<{
      run_uuid: string;
      segments: AggregateSegmentCongestion[];
    }>(`/warehouse/congestion/aggregate?run_uuid=${runUuid}`);
    return data;
  }

  async getSimulationRuns(opts: {
    limit?: number;
    status?: string;
    rqTag?: string;
    conditionLabel?: string;
    hasData?: boolean;
  } = {}): Promise<SimulationRunListResponse> {
    const params = new URLSearchParams();
    params.set("limit", String(opts.limit ?? 200));
    params.set("status", opts.status ?? "all");
    if (opts.rqTag) params.set("rq_tag", opts.rqTag);
    if (opts.conditionLabel) params.set("condition_label", opts.conditionLabel);
    if (opts.hasData) params.set("has_data", "true");
    const { data } = await this.get<SimulationRunListResponse>(
      `/simulation/runs?${params}`,
    );
    return data;
  }

  async getDemoRun(rqTag = "RQ1", conditionLabel?: string): Promise<DemoRun> {
    const params = new URLSearchParams({ rq_tag: rqTag });
    if (conditionLabel) params.set("condition_label", conditionLabel);
    const { data } = await this.get<DemoRun>(
      `/simulation/runs/demo?${params}`,
    );
    return data;
  }

  async getRunMetrics(runUuid: string): Promise<RunMetrics> {
    const { data } = await this.get<RunMetrics>(
      `/simulation/runs/${runUuid}/metrics`,
    );
    return data;
  }

  async getRouteOperators(runUuid: string): Promise<number[]> {
    const { data } = await this.get<{
      run_uuid: string;
      operator_ids: number[];
    }>(`/warehouse/routes/${runUuid}`);
    return data.operator_ids;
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
