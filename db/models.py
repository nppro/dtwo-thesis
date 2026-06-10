"""
DTWO ORM Models — 12-table PostgreSQL schema
=============================================
Storage_Location coordinates (x_cm, y_cm, z_cm) are in centimetres (cm).
Observed range: x ∈ [0, 368] cm, y ∈ [0, 931] cm, z ∈ {1, 2, 3, 4} (shelf level).
Warehouse: 17 parallel aisles, 3-corridor structure, 2,292 storage locations.
Driver: psycopg 3.3.2 [binary] — connection string: postgresql+psycopg://...
        DO NOT use asyncpg dialect anywhere in this project.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from sqlalchemy import (
    Boolean, DateTime, Float, ForeignKey,
    Integer, String, Text, UniqueConstraint, Index, func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from db.base import Base


# ──────────────────────────────────────────────────────────────────────────────
# MODEL 1 — Operator
# ──────────────────────────────────────────────────────────────────────────────

class Operator(Base):
    __tablename__ = "operators"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # Relationships
    pick_events: Mapped[list[PickEvent]] = relationship(
        "PickEvent", back_populates="operator"
    )
    waves: Mapped[list[PickingWave]] = relationship(
        "PickingWave", back_populates="operator"
    )
    orders: Mapped[list[CustomerOrder]] = relationship(
        "CustomerOrder", back_populates="operator"
    )

    def __repr__(self) -> str:
        return f"<Operator {self.code}>"


# ──────────────────────────────────────────────────────────────────────────────
# MODEL 2 — Product
# Source columns in Product.csv: Reference; ABCCOD; Sector
# ──────────────────────────────────────────────────────────────────────────────

class Product(Base):
    __tablename__ = "products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    reference: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    abc_class: Mapped[str] = mapped_column(String, nullable=False)
    sector: Mapped[str] = mapped_column(String, nullable=False)

    # Relationships
    order_lines: Mapped[list[OrderLine]] = relationship(
        "OrderLine", back_populates="product"
    )

    def __repr__(self) -> str:
        return f"<Product {self.reference} [{self.abc_class}]>"


# ──────────────────────────────────────────────────────────────────────────────
# MODEL 3 — StorageLocation
# Source columns in Storage_Location.csv:
#   originalLocation, position, x, y, z
#   (comma-delimited, x/y/z in centimetres)
# ──────────────────────────────────────────────────────────────────────────────

class StorageLocation(Base):
    __tablename__ = "storage_locations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    original_location: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    position_label: Mapped[str | None] = mapped_column(String, nullable=True)
    x_cm: Mapped[float] = mapped_column(Float, nullable=False)   # centimetres
    y_cm: Mapped[float] = mapped_column(Float, nullable=False)   # centimetres
    z_cm: Mapped[float] = mapped_column(Float, nullable=False)   # centimetres
                                                                  # z ∈ {1,2,3,4}
                                                                  # (shelf level only)

    # Relationships
    wave_assignments: Mapped[list[WaveAssignment]] = relationship(
        "WaveAssignment", back_populates="location"
    )
    inventory_cells: Mapped[list["InventoryCell"]] = relationship(
        "InventoryCell", back_populates="location"
    )

    def __repr__(self) -> str:
        return (
            f"<StorageLocation {self.original_location} "
            f"({self.x_cm},{self.y_cm},{self.z_cm})>"
        )


# ──────────────────────────────────────────────────────────────────────────────
# MODEL 4 — CustomerOrder
# Source columns in Customer_Order.csv (semicolon, BOM):
#   codCustomer; orderNumber; orderToCollect; Reference; Size (US);
#   quantity (units); creationDate; waveNumber; operator
# ──────────────────────────────────────────────────────────────────────────────

class CustomerOrder(Base):
    __tablename__ = "customer_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    cod_customer: Mapped[str] = mapped_column(String, nullable=False)
    order_number: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    order_to_collect: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    wave_number: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )  # natural ref to PickingWave (not a strict FK — nullable)
    operator_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("operators.id"), nullable=True
    )

    # Relationships
    operator: Mapped[Operator | None] = relationship(
        "Operator", back_populates="orders"
    )
    order_lines: Mapped[list[OrderLine]] = relationship(
        "OrderLine", back_populates="order"
    )

    def __repr__(self) -> str:
        return f"<CustomerOrder #{self.order_number}>"


# ──────────────────────────────────────────────────────────────────────────────
# MODEL 5 — OrderLine
# Derived from Customer_Order.csv rows
# (one row per product reference × size × quantity)
# ──────────────────────────────────────────────────────────────────────────────

class OrderLine(Base):
    __tablename__ = "order_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customer_orders.id"), nullable=False
    )
    product_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("products.id"), nullable=False
    )
    size_us: Mapped[float | None] = mapped_column(Float, nullable=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)

    # Relationships
    order: Mapped[CustomerOrder] = relationship(
        "CustomerOrder", back_populates="order_lines"
    )
    product: Mapped[Product] = relationship(
        "Product", back_populates="order_lines"
    )
    wave_assignments: Mapped[list[WaveAssignment]] = relationship(
        "WaveAssignment", back_populates="order_line"
    )

    def __repr__(self) -> str:
        return (
            f"<OrderLine order={self.order_id} "
            f"product={self.product_id} qty={self.quantity}>"
        )


# ──────────────────────────────────────────────────────────────────────────────
# MODEL 6 — PickingWave
# Source columns in Picking_Wave.csv (semicolon, BOM):
#   waveNumber; reference; Size (US); quantityToPick (units);
#   locations; operator
# ──────────────────────────────────────────────────────────────────────────────

class PickingWave(Base):
    __tablename__ = "picking_waves"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    wave_number: Mapped[int] = mapped_column(
        Integer, unique=True, nullable=False
    )  # natural key from dataset
    release_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completion_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    operator_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("operators.id"), nullable=True
    )

    # Relationships
    operator: Mapped[Operator | None] = relationship(
        "Operator", back_populates="waves"
    )
    wave_assignments: Mapped[list[WaveAssignment]] = relationship(
        "WaveAssignment", back_populates="wave"
    )

    def __repr__(self) -> str:
        return f"<PickingWave #{self.wave_number}>"


# ──────────────────────────────────────────────────────────────────────────────
# MODEL 7 — WaveAssignment
# Bridge table: PickingWave ↔ OrderLine (line-level granularity)
# Also carries the target StorageLocation for this pick.
# ──────────────────────────────────────────────────────────────────────────────

class WaveAssignment(Base):
    __tablename__ = "wave_assignments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    wave_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("picking_waves.id"), nullable=False
    )
    order_line_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("order_lines.id"), nullable=False
    )
    location_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("storage_locations.id"), nullable=True
    )
    quantity_to_pick: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        UniqueConstraint("wave_id", "order_line_id", name="uq_wave_assignments_wave_id_order_line_id"),
    )

    # Relationships
    wave: Mapped[PickingWave] = relationship(
        "PickingWave", back_populates="wave_assignments"
    )
    order_line: Mapped[OrderLine] = relationship(
        "OrderLine", back_populates="wave_assignments"
    )
    location: Mapped[StorageLocation | None] = relationship(
        "StorageLocation", back_populates="wave_assignments"
    )
    pick_events: Mapped[list[PickEvent]] = relationship(
        "PickEvent", back_populates="wave_assignment"
    )

    def __repr__(self) -> str:
        return f"<WaveAssignment wave={self.wave_id} line={self.order_line_id}>"


# ──────────────────────────────────────────────────────────────────────────────
# MODEL 8 — PickEvent
# One row per atomic pick action during simulation.
# ──────────────────────────────────────────────────────────────────────────────

class PickEvent(Base):
    __tablename__ = "pick_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    wave_assignment_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("wave_assignments.id"), nullable=False
    )
    operator_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("operators.id"), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    travel_distance_cm: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )  # centimetres
    was_blocked: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )

    __table_args__ = (
        Index("ix_pick_events_wave_assignment_id", "wave_assignment_id"),
    )

    # Relationships
    wave_assignment: Mapped[WaveAssignment] = relationship(
        "WaveAssignment", back_populates="pick_events"
    )
    operator: Mapped[Operator] = relationship(
        "Operator", back_populates="pick_events"
    )

    def __repr__(self) -> str:
        return f"<PickEvent wa={self.wave_assignment_id} blocked={self.was_blocked}>"


# ──────────────────────────────────────────────────────────────────────────────
# MODEL 9 — AisleSegment
# Warehouse graph topology.
# capacity = 1: narrow-aisle model — 1 picker already present
# triggers blocking for any arriving picker.
# ──────────────────────────────────────────────────────────────────────────────

class AisleSegment(Base):
    __tablename__ = "aisle_segments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    label: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    x_start_cm: Mapped[float] = mapped_column(Float, nullable=False)  # centimetres
    y_start_cm: Mapped[float] = mapped_column(Float, nullable=False)  # centimetres
    x_end_cm: Mapped[float] = mapped_column(Float, nullable=False)    # centimetres
    y_end_cm: Mapped[float] = mapped_column(Float, nullable=False)    # centimetres
    capacity: Mapped[int] = mapped_column(
        Integer, default=1, nullable=False
    )  # narrow-aisle: occupancy > 1 = blocked

    # Relationships
    congestion_logs: Mapped[list[CongestionLog]] = relationship(
        "CongestionLog", back_populates="aisle_segment"
    )

    def __repr__(self) -> str:
        return f"<AisleSegment {self.label} cap={self.capacity}>"


# ──────────────────────────────────────────────────────────────────────────────
# MODEL 10 — SimulationRun
# One row per experiment run (50 replications × N conditions).
# ──────────────────────────────────────────────────────────────────────────────

class SimulationRun(Base):
    __tablename__ = "simulation_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_uuid: Mapped[str] = mapped_column(
        String, unique=True, nullable=False
    )  # UUID4 string, generated on insert
    rq_tag: Mapped[str] = mapped_column(
        String, nullable=False
    )  # e.g. "RQ1", "RQ2a", "RQ3"
    condition_label: Mapped[str | None] = mapped_column(
        String, nullable=True
    )  # e.g. "joint", "sequential", "ml-predictive", "no-awareness"
    batching_algo: Mapped[str | None] = mapped_column(String, nullable=True)
    routing_algo: Mapped[str | None] = mapped_column(String, nullable=True)
    wave_release_strategy: Mapped[str | None] = mapped_column(String, nullable=True)
    congestion_penalty_weight: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )
    dataset: Mapped[str] = mapped_column(
        String, nullable=False
    )  # e.g. "footwear", "mixed_pallet_boxes"
    replication_index: Mapped[int] = mapped_column(
        Integer, nullable=False
    )  # 1–50
    random_seed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String, default="pending", nullable=False
    )  # pending/running/completed/failed

    # Relationships
    metrics: Mapped[list[SimulationMetric]] = relationship(
        "SimulationMetric", back_populates="run"
    )
    congestion_logs: Mapped[list[CongestionLog]] = relationship(
        "CongestionLog", back_populates="simulation_run"
    )

    def __repr__(self) -> str:
        return (
            f"<SimulationRun {self.rq_tag} "
            f"rep={self.replication_index} [{self.status}]>"
        )


# ──────────────────────────────────────────────────────────────────────────────
# MODEL 11 — CongestionLog
# Per aisle-segment × simulation timestep observation.
# Target: ~48,000 rows per full experiment set (training data for GBT).
# ──────────────────────────────────────────────────────────────────────────────

class CongestionLog(Base):
    __tablename__ = "congestion_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    simulation_run_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("simulation_runs.id"), nullable=False
    )
    aisle_segment_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("aisle_segments.id"), nullable=False
    )
    timestamp_sim: Mapped[float] = mapped_column(
        Float, nullable=False
    )  # simulation clock in seconds
    occupancy: Mapped[int] = mapped_column(
        Integer, nullable=False
    )  # pickers in segment at timestamp
    blocking_probability: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )  # GBT predictor output, 0.0–1.0
    was_blocked: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )  # occupancy > capacity

    __table_args__ = (
        Index(
            "ix_congestion_logs_run_seg",
            "simulation_run_id",
            "aisle_segment_id",
        ),
        Index("ix_congestion_logs_aisle_segment_id", "aisle_segment_id"),
    )

    # Relationships
    simulation_run: Mapped[SimulationRun] = relationship(
        "SimulationRun", back_populates="congestion_logs"
    )
    aisle_segment: Mapped[AisleSegment] = relationship(
        "AisleSegment", back_populates="congestion_logs"
    )

    def __repr__(self) -> str:
        return (
            f"<CongestionLog run={self.simulation_run_id} "
            f"seg={self.aisle_segment_id} "
            f"t={self.timestamp_sim:.1f}s "
            f"occ={self.occupancy}>"
        )


# ──────────────────────────────────────────────────────────────────────────────
# MODEL 12 — SimulationMetric
# EAV pattern: one row per metric per run.
# 6 primary metrics × 50 replications = 300 rows per experiment condition.
# EAV chosen over wide table to allow new metrics without migration.
# ──────────────────────────────────────────────────────────────────────────────

class SimulationMetric(Base):
    __tablename__ = "simulation_metrics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("simulation_runs.id"), nullable=False
    )
    metric_name: Mapped[str] = mapped_column(
        String, nullable=False
    )  # fulfillment_time / travel_distance / congestion_index /
       # labor_utilization / throughput / wave_balance_score
    value: Mapped[float] = mapped_column(Float, nullable=False)
    unit: Mapped[str | None] = mapped_column(
        String, nullable=True
    )  # e.g. "seconds", "cm", "fraction", "lines_per_hour"

    __table_args__ = (
        UniqueConstraint("run_id", "metric_name", name="uq_simulation_metrics_run_id_metric_name"),
        Index("ix_simulation_metrics_run_id", "run_id"),
    )

    # Relationships
    run: Mapped[SimulationRun] = relationship(
        "SimulationRun", back_populates="metrics"
    )

    def __repr__(self) -> str:
        return (
            f"<SimulationMetric run={self.run_id} "
            f"{self.metric_name}={self.value}>"
        )


# ──────────────────────────────────────────────────────────────────────────────
# MODEL 13 — NavigationWaypoint
# Populated once by scripts/ingest.py from Support_Points_Navigation.csv.
# After ingest runs, build_graph() reads waypoints from DB — no CSV at runtime.
# ──────────────────────────────────────────────────────────────────────────────

class NavigationWaypoint(Base):
    __tablename__ = "nav_waypoints"

    id:       Mapped[int]   = mapped_column(Integer, primary_key=True, autoincrement=True)
    label:    Mapped[str]   = mapped_column(String,  unique=True, nullable=False)  # "LC-01"
    x_cm:     Mapped[float] = mapped_column(Float,   nullable=False)
    y_cm:     Mapped[float] = mapped_column(Float,   nullable=False)
    corridor: Mapped[str]   = mapped_column(String,  nullable=False)  # "LC" | "CC" | "RC"

    def __repr__(self) -> str:
        return f"<NavWaypoint {self.label} ({self.x_cm},{self.y_cm})>"


# ──────────────────────────────────────────────────────────────────────────────
# MODEL 14 — WarehouseZone
# 4 static zones that partition the warehouse floor for 3D visualisation.
# Seeded once at startup by scripts/seed_3d_geometry.py.
# All coordinates in centimetres.
# ──────────────────────────────────────────────────────────────────────────────

class WarehouseZone(Base):
    __tablename__ = "warehouse_zones"

    id:            Mapped[int]   = mapped_column(Integer, primary_key=True, autoincrement=True)
    zone_key:      Mapped[str]   = mapped_column(String, unique=True, nullable=False)  # 'left_upper' etc.
    display_name:  Mapped[str]   = mapped_column(String, nullable=False)
    x_min_cm:      Mapped[float] = mapped_column(Float, nullable=False)
    x_max_cm:      Mapped[float] = mapped_column(Float, nullable=False)
    y_min_cm:      Mapped[float] = mapped_column(Float, nullable=False)
    y_max_cm:      Mapped[float] = mapped_column(Float, nullable=False)
    display_color: Mapped[str]   = mapped_column(String, nullable=False)  # hex e.g. '#3b82f6'

    # Relationships
    racks: Mapped[list["RackGeometry"]] = relationship(
        "RackGeometry", back_populates="zone"
    )

    def __repr__(self) -> str:
        return f"<WarehouseZone {self.zone_key}>"


# ──────────────────────────────────────────────────────────────────────────────
# MODEL 15 — RackGeometry
# One record = one back-to-back rack pair (front + back face, 32 cm structural frame).
# Seeded from aisle_segments table by scripts/seed_3d_geometry.py.
# ~150 paired records + any unpaired edge rows.
# All coordinates in centimetres.
# ──────────────────────────────────────────────────────────────────────────────

class RackGeometry(Base):
    __tablename__ = "rack_geometry"

    id:           Mapped[int]         = mapped_column(Integer, primary_key=True, autoincrement=True)
    rack_id:      Mapped[str]         = mapped_column(String, unique=True, nullable=False)  # 'rack_A-24_B-23_y0'
    front_label:  Mapped[str]         = mapped_column(String, nullable=False)               # aisle_segment label, front face
    back_label:   Mapped[str]         = mapped_column(String, nullable=False)               # aisle_segment label, back face
    zone_key:     Mapped[str | None]  = mapped_column(
        String, ForeignKey("warehouse_zones.zone_key"), nullable=True
    )
    x_center_cm:  Mapped[float]       = mapped_column(Float, nullable=False)   # X midpoint of rack group
    y_front_cm:   Mapped[float]       = mapped_column(Float, nullable=False)   # Y of front rack row
    y_back_cm:    Mapped[float]       = mapped_column(Float, nullable=False)   # Y of back rack row (= y_front + 32)
    y_center_cm:  Mapped[float]       = mapped_column(Float, nullable=False)   # Midpoint = y_front + 16
    x_span_cm:    Mapped[float]       = mapped_column(Float, nullable=False)   # X width ≈ 32 cm
    depth_cm:     Mapped[float]       = mapped_column(Float, nullable=False, default=32.0)   # 32 cm paired; 16 cm single
    height_cm:    Mapped[float]       = mapped_column(Float, nullable=False, default=400.0)  # 4 levels × 100 cm
    shelf_count:  Mapped[int]         = mapped_column(Integer, nullable=False, default=4)
    block:        Mapped[str]         = mapped_column(String, nullable=False)               # 'left' or 'right'

    # Relationships
    zone: Mapped["WarehouseZone | None"] = relationship(
        "WarehouseZone", back_populates="racks"
    )
    inventory_cells: Mapped[list["InventoryCell"]] = relationship(
        "InventoryCell", back_populates="rack"
    )

    def __repr__(self) -> str:
        return f"<RackGeometry {self.rack_id} x={self.x_center_cm} y={self.y_front_cm}–{self.y_back_cm}>"


# ──────────────────────────────────────────────────────────────────────────────
# MODEL 16 — PickerRoute
# One row per picker movement waypoint during simulation.
# Written by record_route_event() in warehouse_env.py during each sim run.
# Read by GET /warehouse/routes/{run_uuid}/{operator_id} for route replay.
# All coordinates in centimetres; z_cm=0 in corridors, z_level×100 at pick face.
# ──────────────────────────────────────────────────────────────────────────────

class PickerRoute(Base):
    __tablename__ = "picker_routes"

    id:                Mapped[int]         = mapped_column(Integer, primary_key=True, autoincrement=True)
    simulation_run_id: Mapped[int]         = mapped_column(
        Integer, ForeignKey("simulation_runs.id", ondelete="CASCADE"), nullable=False
    )
    operator_id:       Mapped[int]         = mapped_column(
        Integer, ForeignKey("operators.id"), nullable=False
    )
    waypoint_order:    Mapped[int]         = mapped_column(Integer, nullable=False)
    x_cm:              Mapped[float]       = mapped_column(Float, nullable=False)
    y_cm:              Mapped[float]       = mapped_column(Float, nullable=False)
    z_cm:              Mapped[float]       = mapped_column(Float, nullable=False, default=0.0)  # 0=floor; z_level×100 at pick face
    sim_time_s:        Mapped[float]       = mapped_column(Float, nullable=False)  # SimPy env.now
    event_type:        Mapped[str | None]  = mapped_column(String, nullable=True)  # 'depart'|'arrive'|'pick'|'blocked'|'resume'

    __table_args__ = (
        Index(
            "ix_picker_routes_run_op_order",
            "simulation_run_id", "operator_id", "waypoint_order",
        ),
    )

    def __repr__(self) -> str:
        return (
            f"<PickerRoute run={self.simulation_run_id} op={self.operator_id} "
            f"#{self.waypoint_order} {self.event_type} t={self.sim_time_s:.1f}s>"
        )


# ──────────────────────────────────────────────────────────────────────────────
# MODEL 17 — InventoryCell
# One row = one SKU assigned to one storage location under one scenario.
# Seeded at startup from Class_Based_Storage.csv (storage_type='class_based')
# and Random_Storage.csv (storage_type='random').
#
# The 18 CSV columns are 18 different simulation scenarios (scenario_index 0–17),
# NOT 18 physical bin slots. For 3D rendering, always query one scenario_index
# at a time → working set is ~2,292 rows (one per storage location).
#
# Referenced by GET /warehouse/inventory for 3D box rendering.
# Driver: psycopg 3.3.2 [binary] — never asyncpg.
# ──────────────────────────────────────────────────────────────────────────────

class InventoryCell(Base):
    __tablename__ = "inventory_cells"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # Where
    location_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("storage_locations.id"), nullable=False
    )
    rack_id: Mapped[str | None] = mapped_column(
        String, ForeignKey("rack_geometry.rack_id"), nullable=True
    )  # resolved at seed time by matching aisle prefix to RackGeometry.front_label / back_label

    # What
    sku: Mapped[str] = mapped_column(String, nullable=False)
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    z_level: Mapped[int] = mapped_column(Integer, nullable=False)    # 1–4, extracted from cell_id
    is_front: Mapped[bool] = mapped_column(Boolean, nullable=False)  # true = front face of rack pair

    # Scenario
    scenario_index: Mapped[int] = mapped_column(
        Integer, nullable=False
    )  # 0-based index into the 18 CSV columns (0 = column "1" / "col_1")
    storage_type: Mapped[str] = mapped_column(
        String, nullable=False
    )  # 'class_based' | 'random'
    abc_class: Mapped[str | None] = mapped_column(
        String, nullable=True
    )  # A / B / C — populated from ABCCOD column in Class_Based_Storage; null for Random

    # State (updated during simulation)
    status: Mapped[str] = mapped_column(
        String, default="stored", nullable=False
    )  # 'stored' | 'reserved' | 'empty'

    # Optional metadata
    weight_kg: Mapped[float | None] = mapped_column(Float, nullable=True)
    batch_id: Mapped[str | None] = mapped_column(String, nullable=True)

    __table_args__ = (
        Index("ix_inventory_cells_location_id", "location_id"),
        Index("ix_inventory_cells_rack_id", "rack_id"),
        Index("ix_inventory_cells_sku", "sku"),
        Index(
            "ix_inventory_cells_storage_type_scenario",
            "storage_type", "scenario_index",
        ),
        UniqueConstraint(
            "location_id", "scenario_index", "storage_type",
            name="uq_inventory_cells_location_scenario_type",
        ),
    )

    # Relationships
    location: Mapped["StorageLocation"] = relationship(
        "StorageLocation", back_populates="inventory_cells"
    )
    rack: Mapped["RackGeometry | None"] = relationship(
        "RackGeometry", back_populates="inventory_cells"
    )

    def __repr__(self) -> str:
        return (
            f"<InventoryCell loc={self.location_id} "
            f"scenario={self.scenario_index} [{self.storage_type}] "
            f"sku={self.sku} qty={self.quantity}>"
        )
