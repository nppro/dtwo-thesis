// All coordinates in centimetres
export interface WarehouseDimensions {
  readonly x_min: number;
  readonly x_max: number;
  readonly y_min: number;
  readonly y_max: number;
  readonly height_cm: number;
  readonly unit: "cm";
}

export interface CorridorDescriptor {
  readonly label: "LC" | "CC" | "RC";
  readonly x_cm: number;
  readonly y_start_cm: number;
  readonly y_end_cm: number;
  readonly width_cm: number;
}

export interface WaypointDescriptor {
  readonly label: string; // 'LC-01', 'CC-03', etc.
  readonly x_cm: number;
  readonly y_cm: number;
  readonly corridor: "LC" | "CC" | "RC";
  readonly rack_rows_below_y: number;
  readonly rack_rows_above_y: number;
}

export interface ZoneDescriptor {
  readonly zone_key: "left_upper" | "left_lower" | "right_lower" | "staging";
  readonly display_name: string;
  readonly x_min_cm: number;
  readonly x_max_cm: number;
  readonly y_min_cm: number;
  readonly y_max_cm: number;
  readonly display_color: string; // hex
}

export interface RackDescriptor {
  readonly rack_id: string; // 'rack_A-24_B-23_y0'
  readonly front_label: string; // 'A-24'
  readonly back_label: string; // 'B-23'
  readonly zone_key: string;
  readonly x_center_cm: number;
  readonly y_front_cm: number;
  readonly y_back_cm: number;
  readonly y_center_cm: number;
  readonly x_span_cm: number; // ≈ 288 cm (left block) or ≈ 248 cm (right block) after merging
  readonly depth_cm: number; // 32 for paired, 16 for edge
  readonly height_cm: number; // 400
  readonly shelf_count: number; // 4
  readonly block: "left" | "right";
}

export interface WarehouseLayout {
  readonly dimensions: WarehouseDimensions;
  readonly corridors: readonly CorridorDescriptor[];
  readonly waypoints: readonly WaypointDescriptor[];
  readonly zones: readonly ZoneDescriptor[];
  readonly racks: readonly RackDescriptor[];
  readonly aisle_count: number;
  readonly storage_location_count: number;
}

export interface AisleSegmentCongestion {
  readonly segment_label: string;
  readonly x_start_cm: number;
  readonly y_start_cm: number;
  readonly x_end_cm: number;
  readonly y_end_cm: number;
  readonly occupancy: number;
  readonly blocking_probability: number;
  readonly was_blocked: boolean;
  readonly heat_level: "low" | "medium" | "high";
}

export interface CongestionSnapshot {
  readonly run_uuid: string;
  readonly sim_time_s: number;
  readonly segments: readonly AisleSegmentCongestion[];
}

export interface WebSocketStateUpdate {
  readonly type: "state_update";
  readonly sim_time_s: number;
  readonly wave_number: number;
  readonly pickers_in_aisles: ReadonlyArray<
    Pick<
      AisleSegmentCongestion,
      "segment_label" | "occupancy" | "blocking_probability"
    >
  >;
  readonly active_aisle_count: number;
  readonly blocked_aisle_count: number;
}

export interface WebSocketAlert {
  readonly type: "alert";
  readonly severity: "high" | "medium" | "info";
  readonly message: string;
  readonly aisle: string;
  readonly value: number;
}

export type WebSocketMessage =
  | WebSocketStateUpdate
  | {
      type: "wave_complete";
      wave_number: number;
      metrics: Record<string, number>;
    }
  | {
      type: "run_complete";
      final_metrics: Record<string, number>;
      total_sim_time_s: number;
    }
  | WebSocketAlert;

export interface SimulationRun {
  readonly run_uuid: string;
  readonly rq_tag: string;
  readonly condition_label: string | null;
  readonly status: "running" | "completed" | "failed" | "pending";
  readonly started_at: string | null;
  readonly finished_at: string | null;
  readonly fulfillment_time_s: number | null;
  readonly congestion_index: number | null;
  readonly replication_index: number;
  readonly dataset: string;
  readonly has_congestion_data: boolean;
  readonly has_route_data: boolean;
  readonly congestion_log_count: number;
  readonly route_waypoint_count: number;
}

export interface SimulationRunListResponse {
  readonly total: number;
  readonly runs: readonly SimulationRun[];
}

export interface DemoRun {
  readonly run_uuid: string;
  readonly rq_tag: string;
  readonly condition_label: string | null;
  readonly replication_index: number;
  readonly congestion_log_count: number;
  readonly route_waypoint_count: number;
  readonly fulfillment_time_s: number | null;
  readonly congestion_index: number | null;
}

export interface RunMetrics {
  readonly fulfillment_time_s: number;
  readonly travel_distance_cm: number;
  readonly congestion_index: number;
  readonly labor_utilization: number;
  readonly throughput_lines_per_hour: number;
  readonly wave_balance_score: number;
}

export interface RouteWaypoint {
  readonly order: number;
  readonly x_cm: number;
  readonly y_cm: number;
  readonly z_cm: number;
  readonly sim_time_s: number;
  readonly event_type: "depart" | "arrive" | "pick" | "blocked" | "resume";
}

export interface StorageLocationResult {
  readonly label: string;
  readonly x_cm: number;
  readonly y_cm: number;
  readonly z_level: 1 | 2 | 3 | 4;
  readonly zone: string;
  readonly aisle: string;
  readonly rack_id: string;
  readonly x_span_cm: number; // physical storage bay width
  readonly slot_width_cm: number; // rendered cell width: narrow lower slots, full upper bay
}

export interface InventoryItemMetadata {
  readonly weight: string | null;
  readonly batch_id: string | null;
  readonly abc_class: string | null;
  readonly storage_type: string;
}

export interface InventoryItem {
  readonly cell_id: string; // original_location label, e.g. "A-14-11"
  readonly rack_id: string | null;
  readonly sku: string;
  readonly is_front: boolean;
  readonly scenario_index: number;
  readonly slot_index: number;
  readonly z_level: number;
  readonly status: "stored" | "picking" | "reserved";
  readonly quantity: number;
  readonly metadata: InventoryItemMetadata;
}

export interface InventorySnapshotResponse {
  readonly storage_type: string | null;
  readonly scenario_index: number | null;
  readonly rack_filter: string | null;
  readonly total_items: number;
  readonly items: readonly InventoryItem[];
}

export interface CongestionReplaySnapshot {
  readonly run_uuid: string;
  readonly sim_time_s: number;
  readonly total_duration_s: number;
  readonly segments: readonly AisleSegmentCongestion[];
}

export interface AggregateSegmentCongestion {
  readonly segment_label: string;
  readonly congestion_index: number;
  readonly total_blocks: number;
  readonly total_picks: number;
  readonly heat_level: "low" | "medium" | "high";
}

// Which data source drives the 3D congestion visuals
export type CongestionViewMode = "live" | "replay" | "aggregate";

// Layer visibility state — drives Three.js Group.visible
export interface LayerVisibility {
  heatmap: boolean;
  pickerRoutes: boolean;
  blockedZones: boolean;
  skuDensity: boolean;
  navLayer: boolean;
  accessPoints: boolean;
}
