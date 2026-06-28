"""
DTWO API — Pydantic v2 Request/Response Schemas (S10)
=====================================================
All schemas used by the FastAPI route layer.

Sections:
  1. Simulation schemas
  2. Optimizer schemas
  3. Warehouse schemas
  4. Health schemas

Validation rules:
  - batching_algo ∈ {"fcfs", "static_penalty", "posthoc_penalty", "ml_predictive"}
  - routing_algo  ∈ {"s_shape", "largest_gap", "congestion_aware"}
  - congestion_penalty_weight ∈ [0.0, 1.0]
  - edge_inflation_factor      ∈ [1.0, 5.0]
"""
from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, Field, field_validator

# ── Allowed values ─────────────────────────────────────────────────────────────

_BATCHING_ALGOS = {"fcfs", "static_penalty", "posthoc_penalty", "ml_predictive"}
_ROUTING_ALGOS  = {"s_shape", "largest_gap", "congestion_aware"}


# ══════════════════════════════════════════════════════════════════════════════
# 1. Simulation schemas
# ══════════════════════════════════════════════════════════════════════════════

class SimulationRunRequest(BaseModel):
    """POST /simulation/run — trigger a new simulation."""

    wave_id: int = Field(..., description="DB primary key of the PickingWave to simulate")
    batching_algo: str = Field("fcfs", description="Batching algorithm identifier")
    routing_algo: str  = Field("s_shape", description="Routing algorithm identifier")
    congestion_penalty_weight: float = Field(
        0.5, ge=0.0, le=1.0,
        description="λ — congestion penalty weight ∈ [0.0, 1.0]"
    )
    edge_inflation_factor: float = Field(
        3.0, ge=1.0, le=5.0,
        description="Graph edge inflation for congestion-aware routing ∈ [1.0, 5.0]"
    )
    rq_tag: str = Field("API", description="Research-question tag for this run")
    condition_label: str = Field("manual", description="Human-readable condition label")

    @field_validator("batching_algo")
    @classmethod
    def validate_batching_algo(cls, v: str) -> str:
        if v not in _BATCHING_ALGOS:
            raise ValueError(
                f"batching_algo must be one of {sorted(_BATCHING_ALGOS)}, got '{v}'"
            )
        return v

    @field_validator("routing_algo")
    @classmethod
    def validate_routing_algo(cls, v: str) -> str:
        if v not in _ROUTING_ALGOS:
            raise ValueError(
                f"routing_algo must be one of {sorted(_ROUTING_ALGOS)}, got '{v}'"
            )
        return v


class SimulationRunResponse(BaseModel):
    """Returned immediately from POST /simulation/run (HTTP 202)."""

    run_id: int
    run_uuid: str
    status: str          # "running" | "completed" | "failed"
    wave_id: int
    batching_algo: str
    routing_algo: str


class SimulationResultResponse(BaseModel):
    """GET /simulation/{run_id}/results — full result including metrics."""

    run_id: int
    run_uuid: str
    status: str
    wave_id: int | None
    batching_algo: str | None
    routing_algo: str | None
    congestion_penalty_weight: float | None
    metrics: dict[str, float]        # metric_name → value (empty if still running)
    created_at: str | None           # ISO datetime string


class MetricSummary(BaseModel):
    """One metric for a simulation run."""

    metric_name: str
    value: float
    unit: str


class SimulationMetricsResponse(BaseModel):
    """GET /simulation/{run_id}/metrics — lightweight metrics list."""

    run_id: int
    status: str
    metrics: list[MetricSummary]


# ══════════════════════════════════════════════════════════════════════════════
# 2. Optimizer schemas
# ══════════════════════════════════════════════════════════════════════════════

class BatchRequest(BaseModel):
    """POST /optimizer/batch — run batching on a wave."""

    wave_id: int
    batching_algo: str = Field("ml_predictive", description="Batching algorithm identifier")
    congestion_penalty_weight: float = Field(
        0.5, ge=0.0, le=1.0, description="λ ∈ [0.0, 1.0]"
    )

    @field_validator("batching_algo")
    @classmethod
    def validate_batching_algo(cls, v: str) -> str:
        if v not in _BATCHING_ALGOS:
            raise ValueError(
                f"batching_algo must be one of {sorted(_BATCHING_ALGOS)}, got '{v}'"
            )
        return v


class BatchResponse(BaseModel):
    """Response from POST /optimizer/batch."""

    wave_id: int
    batching_algo: str
    n_batches: int
    batches: list[dict]   # [{"batch_idx": 0, "wa_ids": [...], "total_qty": N}]
    elapsed_ms: float


class RouteRequest(BaseModel):
    """POST /optimizer/route — compute pick route for a list of locations."""

    locations: list[dict] = Field(
        ...,
        description='[{"original_location": "A-01-003", "x_cm": 100.0, "y_cm": 200.0}]',
    )
    routing_algo: str = Field("s_shape", description="Routing algorithm identifier")
    aisle_block_probs: dict[str, float] | None = Field(
        None,
        description="Aisle label → blocking probability (required for congestion_aware display)",
    )

    @field_validator("routing_algo")
    @classmethod
    def validate_routing_algo(cls, v: str) -> str:
        if v not in {"s_shape", "largest_gap"}:
            raise ValueError(
                "routing_algo for /optimizer/route must be 's_shape' or 'largest_gap'"
            )
        return v


class RouteResponse(BaseModel):
    """Response from POST /optimizer/route."""

    routing_algo: str
    route: list[str]     # ordered list of original_location strings
    n_picks: int
    elapsed_ms: float


# ══════════════════════════════════════════════════════════════════════════════
# 3. Warehouse schemas
# ══════════════════════════════════════════════════════════════════════════════

class WarehouseNode(BaseModel):
    """One node in the warehouse graph."""

    id: str
    node_type: str    # "loc" | "nav"
    x: float
    y: float


class WarehouseEdge(BaseModel):
    """One edge in the warehouse graph."""

    source: str
    target: str
    weight: float
    edge_type: str    # "aisle" | "corridor" | "corridor_entry"


class WarehouseGraphResponse(BaseModel):
    """GET /warehouse/graph — serialised graph snapshot."""

    n_nodes: int
    n_edges: int
    nodes: list[WarehouseNode]
    edges: list[WarehouseEdge]


class AisleHeatmapEntry(BaseModel):
    """Congestion statistics for one aisle in a simulation run."""

    aisle_label: str
    congestion_index: float    # fraction of picks blocked in this aisle
    total_blocks: int
    total_picks: int


class WarehouseHeatmapResponse(BaseModel):
    """GET /warehouse/heatmap/{run_id} — congestion heatmap for a run."""

    run_id: int
    aisles: list[AisleHeatmapEntry]


# ══════════════════════════════════════════════════════════════════════════════
# 3b. 3D Warehouse / layout schemas (3D simulation phase)
# ══════════════════════════════════════════════════════════════════════════════

class WarehouseDimensions(BaseModel):
    x_min: float
    x_max: float
    y_min: float
    y_max: float
    height_cm: float
    unit: str = "cm"


class CorridorDescriptor(BaseModel):
    label: str           # "LC" | "CC" | "RC"
    x_cm: float
    y_start_cm: float
    y_end_cm: float
    width_cm: float


class WaypointDescriptor(BaseModel):
    label: str           # "LC-01"
    x_cm: float
    y_cm: float
    corridor: str
    rack_rows_below_y: float | None = None   # Y of rack row south of this waypoint
    rack_rows_above_y: float | None = None   # Y of rack row north of this waypoint


class ZoneDescriptor(BaseModel):
    zone_key: str
    display_name: str
    x_min_cm: float
    x_max_cm: float
    y_min_cm: float
    y_max_cm: float
    display_color: str


class RackDescriptor(BaseModel):
    rack_id: str
    front_label: str
    back_label: str
    x_center_cm: float
    y_front_cm: float
    y_back_cm: float
    y_center_cm: float
    x_span_cm: float
    depth_cm: float
    height_cm: float
    shelf_count: int
    block: str
    zone_key: str | None


class WarehouseLayoutResponse(BaseModel):
    """GET /warehouse/layout — full static 3D scene descriptor."""
    dimensions: WarehouseDimensions
    corridors: list[CorridorDescriptor]
    waypoints: list[WaypointDescriptor]
    zones: list[ZoneDescriptor]
    racks: list[RackDescriptor]
    aisle_count: int
    storage_location_count: int


class CongestionSegment(BaseModel):
    segment_label: str
    x_start_cm: float
    y_start_cm: float
    x_end_cm: float
    y_end_cm: float
    occupancy: int
    blocking_probability: float
    was_blocked: bool
    heat_level: str    # "low" | "medium" | "high"


class CongestionLiveResponse(BaseModel):
    """GET /warehouse/congestion/live — latest congestion state for all aisle segments."""
    run_uuid: str
    sim_time_s: float
    segments: list[CongestionSegment]


class CongestionHistoryPoint(BaseModel):
    sim_time_s: float
    occupancy: int
    blocking_probability: float


class CongestionHistoryResponse(BaseModel):
    """GET /warehouse/congestion/history — time-series for one aisle segment."""
    segment_label: str
    history: list[CongestionHistoryPoint]


class CongestionReplayResponse(BaseModel):
    """GET /warehouse/congestion/at — last-known state per segment at sim time t."""
    run_uuid: str
    sim_time_s: float          # requested t
    total_duration_s: float    # MAX(timestamp_sim) — scrubber range
    segments: list[CongestionSegment]


class AggregateSegment(BaseModel):
    """Whole-run congestion statistics for one aisle segment."""
    segment_label: str
    congestion_index: float    # SUM(was_blocked) / COUNT(*)
    total_blocks: int
    total_picks: int
    heat_level: str            # "low" | "medium" | "high"


class CongestionAggregateResponse(BaseModel):
    """GET /warehouse/congestion/aggregate — whole-run congestion footprint."""
    run_uuid: str
    segments: list[AggregateSegment]


class SimulationRunListItem(BaseModel):
    """One item in GET /simulation/runs list."""
    run_uuid: str
    rq_tag: str
    condition_label: str | None
    status: str
    started_at: str | None
    finished_at: str | None
    fulfillment_time_s: float | None
    congestion_index: float | None
    replication_index: int
    dataset: str
    has_congestion_data: bool = False
    has_route_data: bool = False
    congestion_log_count: int = 0
    route_waypoint_count: int = 0


class SimulationRunListResponse(BaseModel):
    """GET /simulation/runs."""
    total: int
    runs: list[SimulationRunListItem]


class DemoRunResponse(BaseModel):
    """GET /simulation/runs/demo — best pre-run UUID for 3D replay."""
    run_uuid: str
    rq_tag: str
    condition_label: str | None
    replication_index: int
    congestion_log_count: int
    route_waypoint_count: int
    fulfillment_time_s: float | None
    congestion_index: float | None


class RunMetricsResponse(BaseModel):
    """GET /simulation/runs/{run_uuid}/metrics — 6-metric dict."""
    fulfillment_time_s: float | None
    travel_distance_cm: float | None
    congestion_index: float | None
    labor_utilization: float | None
    throughput_lines_per_hour: float | None
    wave_balance_score: float | None


class PickerWaypoint(BaseModel):
    order: int
    x_cm: float
    y_cm: float
    z_cm: float
    sim_time_s: float
    event_type: str | None


class PickerRouteResponse(BaseModel):
    """GET /warehouse/routes/{run_uuid}/{operator_id}."""
    operator_id: int
    waypoints: list[PickerWaypoint]


class RouteOperatorsResponse(BaseModel):
    """GET /warehouse/routes/{run_uuid} — operator IDs with recorded routes."""
    run_uuid: str
    operator_ids: list[int]


class StorageLocationResult(BaseModel):
    label: str
    x_cm: float
    y_cm: float
    z_level: int
    zone: str | None
    aisle: str | None
    rack_id: str | None
    x_span_cm: float | None
    slot_width_cm: float | None


class StorageLocationSearchResponse(BaseModel):
    """GET /warehouse/storage_locations."""
    results: list[StorageLocationResult]


# ══════════════════════════════════════════════════════════════════════════════
# 3c. Inventory Snapshot schemas (GET /warehouse/inventory)
# ══════════════════════════════════════════════════════════════════════════════

class InventoryItemMetadata(BaseModel):
    weight: str | None = None        # e.g. "1.5kg" — null until weight data available
    batch_id: str | None = None      # e.g. "B-2026-05"
    abc_class: str | None = None     # "A" / "B" / "C" — null for random storage
    storage_type: str                # "class_based" | "random"


class InventoryItem(BaseModel):
    cell_id: str                     # e.g. "A-24-11"
    rack_id: str | None              # e.g. "rack_A-24_B-23_y0_left"; null if unresolved
    sku: str                         # raw reference code from CSV, e.g. "8551FLX"
    is_front: bool                   # true = front face of rack pair
    scenario_index: int              # 0-based (0–17)
    z_level: int                     # shelf level 1–4
    slot_index: int                  # 0-based column index within (rack_id, is_front),
                                     # ordered left→right by x_cm. Used by Three.js
                                     # InstancedMesh to position each box horizontally.
    status: str                      # "stored" | "reserved" | "empty"
    quantity: float
    metadata: InventoryItemMetadata


class RackSummary(BaseModel):
    rack_id: str
    item_count: int
    fill_ratio: float                # 0.0–1.0, items / total capacity


class InventorySnapshotResponse(BaseModel):
    """GET /warehouse/inventory — per-cell SKU snapshot for 3D box rendering."""
    storage_type: str | None         # which policy was queried; null = all
    scenario_index: int | None       # which of the 18 scenarios; null = all
    rack_filter: str | None          # rack_id if filtered, else null
    total_items: int
    racks: list[RackSummary]         # per-rack summary for LOD heatmap on FE
    items: list[InventoryItem]


# ══════════════════════════════════════════════════════════════════════════════
# 4. Health schemas
# ══════════════════════════════════════════════════════════════════════════════

class HealthServiceStatus(BaseModel):
    """Status of one backing service."""

    name: str
    status: str             # "ok" | "degraded" | "unavailable"
    detail: str | None = None


class HealthServicesResponse(BaseModel):
    """GET /health/services — dependency health check."""

    overall: str            # "ok" | "degraded" | "unavailable"
    services: list[HealthServiceStatus]
