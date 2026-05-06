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
