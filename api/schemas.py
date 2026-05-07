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
# 3b. Warehouse cells schema (added S15c)
# ══════════════════════════════════════════════════════════════════════════════

class ShelfCellSchema(BaseModel):
    """Bounding box of one shelf cell in warehouse centimetres."""
    x1: float
    y1: float
    x2: float
    y2: float


class CellsMetaSchema(BaseModel):
    wh_x_range: tuple[float, float]        # [86.0, 666.0]
    wh_y_range: tuple[float, float]        # [0.0, 1440.0]
    level_heights_cm: dict[str, float]     # {"1":0,"2":30,"3":60,"4":90}
    shelf_height_cm: float                 # 25.0


class NavWaypointSchema(BaseModel):
    label: str
    x: float
    y: float
    corridor: str                          # "LC" | "CC" | "RC"


class WarehouseCellsResponse(BaseModel):
    """
    GET /api/warehouse/cells — per-level shelf cell coordinates for 3D rendering.
    cells keys are string level numbers: "1","2","3","4".
    """
    meta: CellsMetaSchema
    cells: dict[str, list[ShelfCellSchema]]
    waypoints: list[NavWaypointSchema]


class WarehouseLayoutItem(BaseModel):
    """One entry in the layout catalogue — used to populate the frontend selectbox."""
    z_level: int
    label: str           # human-readable, e.g. "Level 1 — Ground"
    height_cm: float     # vertical position of this level in the 3D scene
    n_cells: int         # total shelf cells on this level


class WarehouseLayoutsResponse(BaseModel):
    """GET /warehouse/layouts — available layouts for the selectbox."""
    layouts: list[WarehouseLayoutItem]


class WarehouseLevelCellsResponse(BaseModel):
    """
    GET /api/warehouse/cells/{z_level} — shelf cells for a single vertical level.
    z_level ∈ {1, 2, 3, 4} corresponds to Layout_Z{n}.0.svg.
    """
    z_level: int
    n_cells: int
    cells: list[ShelfCellSchema]
    meta: CellsMetaSchema
    waypoints: list[NavWaypointSchema]


# ══════════════════════════════════════════════════════════════════════════════
# 3c. 3D Scene schemas (added S16)
# ══════════════════════════════════════════════════════════════════════════════

class SceneBounds(BaseModel):
    """Authoritative warehouse coordinate bounds in cm."""
    x_min: float          # 86.0
    x_max: float          # 666.0
    y_min: float          # 0.0
    y_max: float          # 1440.0
    z_min: float          # 0.0    (ground level)
    z_max: float          # 115.0  (top shelf + shelf height)
    center_x: float       # 376.0
    center_y: float       # 720.0


class SceneCamera(BaseModel):
    """Suggested initial Three.js camera configuration."""
    position: tuple[float, float, float]   # [cx, depth*0.8, depth*1.1]
    target:   tuple[float, float, float]   # [cx, 0.0, cy]
    fov:  float                            # 45.0
    near: float                            # 1.0
    far:  float                            # 5000.0


class SceneCellItem(BaseModel):
    """
    One shelf cell with pre-computed centre position and size.
    Ready to pass directly to THREE.InstancedMesh.
    """
    loc_id: str | None   # matched original_location if available, else None
    cx:     float        # centre x (cm)
    cy:     float        # centre y / depth (cm)
    cz:     float        # height above floor (cm) — maps to Three.js y
    width:  float        # x size (cm)
    depth:  float        # y size (cm)
    height: float        # z size — always 25.0 cm (shelf_height_cm)


class SceneShelfRow(BaseModel):
    """
    Bounding box of one shelf row = all locations in (aisle, z_level).
    Used for wireframe shelf-frame rendering.
    """
    aisle_id:    str
    zone:        str
    z_level:     int
    x_min:       float
    x_max:       float
    y_min:       float
    y_max:       float
    height_cm:   float    # vertical position of this level
    n_locations: int


class SceneCorridorWaypoint(BaseModel):
    label: str
    x:     float
    y:     float


class SceneCorridor(BaseModel):
    """
    One corridor spine (LC / CC / RC).
    Waypoints are ordered by y_cm — connect consecutively for Three.js lines.
    """
    corridor_id: str                          # "LC" | "CC" | "RC"
    label:       str                          # "Left Corridor" etc.
    x_approx:    float                        # representative x for the spine
    waypoints:   list[SceneCorridorWaypoint]


class SceneAisleSegment(BaseModel):
    """One aisle segment — either from aisle_segments table or derived."""
    label:    str
    x_start:  float
    y_start:  float
    x_end:    float
    y_end:    float
    capacity: int    # 1 = narrow aisle (single-picker)


class WarehouseSceneResponse(BaseModel):
    """
    GET /api/warehouse/scene — complete static Layer 1 geometry.
    Single call at app startup. Cache-Control: public, max-age=3600.
    All coordinates in cm. Frontend owns Three.js unit mapping.
    """
    bounds:         SceneBounds
    camera:         SceneCamera
    shelf_rows:     list[SceneShelfRow]            # grouped by (aisle, z_level)
    cells:          dict[str, list[SceneCellItem]] # keyed "1"–"4"
    corridors:      list[SceneCorridor]            # LC / CC / RC
    aisle_segments: list[SceneAisleSegment]


# ── Layer 2 dynamic schemas ──────────────────────────────────────────────────

class CellStatusItem(BaseModel):
    loc_id:  str
    x:       float
    y:       float
    z_level: int
    status:  str    # "occupied" | "empty"


class WaveStatusResponse(BaseModel):
    """GET /api/warehouse/scene/status?wave_id={id}"""
    wave_id:     int
    total_cells: int
    occupied:    int
    empty:       int
    cells:       list[CellStatusItem]


# ── WebSocket message schemas ────────────────────────────────────────────────

class WsCellUpdate(BaseModel):
    type:    str = "cell_update"
    wave_id: int
    updates: list[dict]   # [{"loc_id": str, "status": str}]


class WsPickerPosition(BaseModel):
    type:          str = "picker_position"
    operator_code: str
    x:             float
    y:             float
    z_level:       int


class WsCongestionUpdate(BaseModel):
    type:             str = "congestion_update"
    aisle_label:      str
    congestion_index: float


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
