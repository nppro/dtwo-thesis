"""
DTWO API — Warehouse Routes (S10 + 3D simulation phase)
=========================================================
Existing endpoints (DO NOT MODIFY):
  GET /warehouse/graph               — serialised graph (nodes + edges)
  GET /warehouse/heatmap/{run_id}    — congestion heatmap (by int run_id)

New endpoints (3D simulation phase):
  GET /warehouse/layout              — full static 3D scene descriptor (C1)
  GET /warehouse/congestion/live     — latest congestion state for all segments (C2)
  GET /warehouse/congestion/history  — time-series for one aisle segment (C3)
  GET /warehouse/congestion/at       — replay snapshot at sim time t (C4)
  GET /warehouse/congestion/aggregate — whole-run congestion footprint (C5)
  GET /warehouse/routes/{run_uuid}/{operator_id}  — picker route replay (C6)
  GET /warehouse/storage_locations   — fuzzy search + rack expansion (C7)

Geometry convention: all x,y coordinates in centimetres; z in centimetres.
Cache: /layout has 60 s TTL via Cache-Control response header.
"""
from __future__ import annotations

import logging

import networkx as nx
from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import text

from api.deps import AsyncDB, CachedGraph
from api.schemas import (
    AggregateSegment,
    AisleHeatmapEntry,
    CongestionAggregateResponse,
    CongestionHistoryPoint,
    CongestionHistoryResponse,
    CongestionLiveResponse,
    CongestionReplayResponse,
    CongestionSegment,
    CorridorDescriptor,
    InventoryItem,
    InventoryItemMetadata,
    InventorySnapshotResponse,
    PickerRouteResponse,
    PickerWaypoint,
    RackDescriptor,
    RackSummary,
    RouteOperatorsResponse,
    StorageLocationResult,
    StorageLocationSearchResponse,
    WarehouseDimensions,
    WarehouseEdge,
    WarehouseGraphResponse,
    WarehouseHeatmapResponse,
    WarehouseLayoutResponse,
    WarehouseNode,
    WaypointDescriptor,
    ZoneDescriptor,
)

logger = logging.getLogger("dtwo.api.warehouse")

router = APIRouter()


@router.get("/graph", response_model=WarehouseGraphResponse)
async def get_warehouse_graph(
    graph: CachedGraph,
    limit: int = Query(default=0, description="Max nodes to return; 0 = all"),
) -> WarehouseGraphResponse:
    """
    Return the warehouse navigation graph as a list of nodes and edges.

    Performance note: the full graph has ~2,300 nodes and ~3,000+ edges.
    Use `limit` to cap node count for lighter payloads (edges always returned in full).
    """
    if graph is None:
        raise HTTPException(
            status_code=503,
            detail="Warehouse graph unavailable — check NAV_CSV path and restart",
        )

    # ── Serialise nodes ────────────────────────────────────────────────────────
    all_nodes = list(graph.nodes(data=True))
    if limit and limit > 0:
        all_nodes = all_nodes[:limit]

    nodes: list[WarehouseNode] = []
    for node_id, attrs in all_nodes:
        nodes.append(
            WarehouseNode(
                id=str(node_id),
                node_type=str(attrs.get("node_type", "nav")),
                x=float(attrs.get("x_cm", attrs.get("x", 0.0))),
                y=float(attrs.get("y_cm", attrs.get("y", 0.0))),
            )
        )

    # ── Serialise edges ────────────────────────────────────────────────────────
    edges: list[WarehouseEdge] = []
    for u, v, attrs in graph.edges(data=True):
        edges.append(
            WarehouseEdge(
                source=str(u),
                target=str(v),
                weight=float(attrs.get("weight", 1.0)),
                edge_type=str(attrs.get("edge_type", "corridor")),
            )
        )

    return WarehouseGraphResponse(
        n_nodes=graph.number_of_nodes(),
        n_edges=graph.number_of_edges(),
        nodes=nodes,
        edges=edges,
    )


@router.get("/heatmap/{run_id}", response_model=WarehouseHeatmapResponse)
async def get_warehouse_heatmap(
    run_id: int,
    db: AsyncDB,
) -> WarehouseHeatmapResponse:
    """
    Return per-aisle congestion statistics for a completed simulation run.

    Queries CongestionLog JOIN AisleSegment, groups by aisle_label,
    and computes congestion_index = SUM(was_blocked) / COUNT(*) per aisle.

    Returns 404 if no congestion logs exist for the given run_id.
    """
    result = await db.execute(
        text(
            """
            SELECT
                a.label                                          AS aisle_label,
                SUM(CASE WHEN cl.was_blocked THEN 1 ELSE 0 END) AS total_blocks,
                COUNT(*)                                         AS total_picks
            FROM congestion_logs cl
            JOIN aisle_segments a ON cl.aisle_segment_id = a.id
            WHERE cl.simulation_run_id = :run_id
            GROUP BY a.label
            ORDER BY a.label
            """
        ),
        {"run_id": run_id},
    )
    rows = result.fetchall()

    if not rows:
        raise HTTPException(
            status_code=404,
            detail=f"No congestion logs found for run_id={run_id}",
        )

    aisles: list[AisleHeatmapEntry] = []
    for row in rows:
        aisle_label  = str(row[0])
        total_blocks = int(row[1])
        total_picks  = int(row[2])
        congestion_index = total_blocks / total_picks if total_picks > 0 else 0.0
        aisles.append(
            AisleHeatmapEntry(
                aisle_label=aisle_label,
                congestion_index=congestion_index,
                total_blocks=total_blocks,
                total_picks=total_picks,
            )
        )

    return WarehouseHeatmapResponse(run_id=run_id, aisles=aisles)


# ══════════════════════════════════════════════════════════════════════════════
# C1 — GET /warehouse/layout
# Full static 3D scene descriptor.  Frontend builds its entire Three.js scene
# from this response — no geometry is hardcoded in the frontend.
# Cache-Control: max-age=60 (static layout data).
# ══════════════════════════════════════════════════════════════════════════════

# Waypoint access map: each corridor waypoint gives access to two rack rows.
# Derived from the 90 cm repeating unit: waypoint at y=n+61 accesses
# rack row at y=n+32 (below) and y=n+90 (above), corrected for the warehouse
# coordinate system where y increases northward.
_STORAGE_BAY_WIDTH_CM = 32.0
_LOWER_SLOT_WIDTH_CM = 16.0


def _slot_width_for_level(z_level: int) -> float:
    """Return the rendered width for one storage cell, not the whole rack row."""
    return _STORAGE_BAY_WIDTH_CM if z_level >= 3 else _LOWER_SLOT_WIDTH_CM


def _adjacent_rack_faces(y_cm: float, rack_face_ys: list[float]) -> tuple[float, float]:
    """Return nearest rack-face rows below and above a corridor waypoint."""
    if not rack_face_ys:
        return y_cm, y_cm

    below = [y for y in rack_face_ys if y <= y_cm]
    above = [y for y in rack_face_ys if y >= y_cm]
    below_y = max(below) if below else rack_face_ys[0]
    above_y = min(above) if above else rack_face_ys[-1]
    return below_y, above_y


@router.get("/layout", response_model=WarehouseLayoutResponse)
async def get_warehouse_layout(db: AsyncDB) -> WarehouseLayoutResponse:
    """
    Return the complete static 3D scene descriptor.

    The frontend builds its entire Three.js scene from this single response.
    All coordinates are in centimetres.  Cache for 60 seconds on the client.
    """
    # ── Corridors (hardcoded from verified layout geometry) ───────────────────
    corridors = [
        CorridorDescriptor(label="LC", x_cm=66.0,  y_start_cm=-29.0, y_end_cm=1471.0, width_cm=20.0),
        CorridorDescriptor(label="CC", x_cm=403.0, y_start_cm=-29.0, y_end_cm=1471.0, width_cm=20.0),
        CorridorDescriptor(label="RC", x_cm=686.0, y_start_cm=631.0, y_end_cm=1471.0, width_cm=20.0),
    ]

    # ── Zones from warehouse_zones table ─────────────────────────────────────
    zone_rows = await db.execute(
        text(
            "SELECT zone_key, display_name, x_min_cm, x_max_cm, y_min_cm, y_max_cm, display_color "
            "FROM warehouse_zones ORDER BY zone_key"
        )
    )
    zones = [
        ZoneDescriptor(
            zone_key=str(r[0]),
            display_name=str(r[1]),
            x_min_cm=float(r[2]),
            x_max_cm=float(r[3]),
            y_min_cm=float(r[4]),
            y_max_cm=float(r[5]),
            display_color=str(r[6]),
        )
        for r in zone_rows.fetchall()
    ]

    # ── Racks from rack_geometry table ────────────────────────────────────────
    rack_rows = await db.execute(
        text(
            """
            SELECT rack_id, front_label, back_label, x_center_cm, y_front_cm,
                   y_back_cm, y_center_cm, x_span_cm, depth_cm, height_cm,
                   shelf_count, block, zone_key
            FROM rack_geometry
            ORDER BY block, y_front_cm, x_center_cm
            """
        )
    )
    racks = [
        RackDescriptor(
            rack_id=str(r[0]),
            front_label=str(r[1]),
            back_label=str(r[2]),
            x_center_cm=float(r[3]),
            y_front_cm=float(r[4]),
            y_back_cm=float(r[5]),
            y_center_cm=float(r[6]),
            x_span_cm=float(r[7]),
            depth_cm=float(r[8]),
            height_cm=float(r[9]),
            shelf_count=int(r[10]),
            block=str(r[11]),
            zone_key=str(r[12]) if r[12] else None,
        )
        for r in rack_rows.fetchall()
    ]

    rack_face_ys = sorted({
        y
        for rack in racks
        for y in (rack.y_front_cm, rack.y_back_cm)
    })

    # ── Waypoints from nav_waypoints table ────────────────────────────────────
    wp_rows = await db.execute(
        text("SELECT label, x_cm, y_cm, corridor FROM nav_waypoints ORDER BY label")
    )
    waypoints = []
    for row in wp_rows.fetchall():
        label, x_cm, y_cm, corridor = row
        below_y, above_y = _adjacent_rack_faces(float(y_cm), rack_face_ys)
        waypoints.append(WaypointDescriptor(
            label=str(label),
            x_cm=float(x_cm),
            y_cm=float(y_cm),
            corridor=str(corridor),
            rack_rows_below_y=below_y,
            rack_rows_above_y=above_y,
        ))

    # ── Counts ────────────────────────────────────────────────────────────────
    aisle_count_row = await db.execute(text("SELECT COUNT(*) FROM aisle_segments"))
    aisle_count = int(aisle_count_row.scalar() or 0)

    loc_count_row = await db.execute(text("SELECT COUNT(*) FROM storage_locations"))
    storage_location_count = int(loc_count_row.scalar() or 0)

    return WarehouseLayoutResponse(
        dimensions=WarehouseDimensions(
            x_min=66.0, x_max=686.0,
            y_min=0.0,  y_max=1440.0,
            height_cm=400.0,
            unit="cm",
        ),
        corridors=corridors,
        waypoints=waypoints,
        zones=zones,
        racks=racks,
        aisle_count=aisle_count,
        storage_location_count=storage_location_count,
    )


# ══════════════════════════════════════════════════════════════════════════════
# C2 — GET /warehouse/congestion/live?run_uuid={uuid}
# Primary heatmap data source.  Returns the latest congestion state for all
# 300 aisle segments.  Poll interval from frontend: 500 ms.
# heat_level: blocking_prob < 0.3 → "low" · < 0.7 → "medium" · ≥ 0.7 → "high"
# ══════════════════════════════════════════════════════════════════════════════

def _heat_level(
    blocking_prob: float,
    occupancy: int = 0,
    was_blocked: bool = False,
) -> str:
    """
    Map congestion state to a heat bucket.

    blocking_probability is the GBT predictor output and is logged as NULL in
    congestion_logs (the simulator writes None; only the batching objective
    consumes live predictions). With COALESCE(...) = 0.0 the probability alone
    classifies EVERY segment "low" — so fall back to observed signals: a
    segment whose latest event was an actual block is hot; pre-entry
    occupancy ≥ 1 (capacity-1 narrow aisle already occupied at dispatch)
    is contended.
    """
    if was_blocked or blocking_prob >= 0.7:
        return "high"
    if occupancy >= 1 or blocking_prob >= 0.3:
        return "medium"
    return "low"


@router.get("/congestion/live", response_model=CongestionLiveResponse)
async def get_congestion_live(
    db: AsyncDB,
    run_uuid: str = Query(..., description="UUID of the simulation run"),
) -> CongestionLiveResponse:
    """
    Return the latest congestion state for all 300 aisle segments.

    Queries congestion_logs at the maximum timestamp_sim for the given run.
    If no logs exist yet, returns an empty segments list with sim_time_s=0.
    """
    # Resolve run_id from run_uuid
    run_id_row = await db.execute(
        text("SELECT id FROM simulation_runs WHERE run_uuid = :uuid"),
        {"uuid": run_uuid},
    )
    run_id_val = run_id_row.scalar_one_or_none()
    if run_id_val is None:
        raise HTTPException(status_code=404, detail=f"run_uuid '{run_uuid}' not found")

    run_id = int(run_id_val)

    result = await db.execute(
        text(
            """
            SELECT
                a.label            AS segment_label,
                a.x_start_cm,
                a.y_start_cm,
                a.x_end_cm,
                a.y_end_cm,
                c.occupancy,
                COALESCE(c.blocking_probability, 0.0) AS blocking_probability,
                c.was_blocked,
                c.timestamp_sim
            FROM congestion_logs c
            JOIN aisle_segments a ON c.aisle_segment_id = a.id
            WHERE c.simulation_run_id = :run_id
              AND c.timestamp_sim = (
                    SELECT MAX(timestamp_sim)
                    FROM congestion_logs
                    WHERE simulation_run_id = :run_id
                  )
            ORDER BY a.label
            """
        ),
        {"run_id": run_id},
    )
    rows = result.fetchall()

    sim_time_s = float(rows[0][8]) if rows else 0.0
    segments = [
        CongestionSegment(
            segment_label=str(r[0]),
            x_start_cm=float(r[1]),
            y_start_cm=float(r[2]),
            x_end_cm=float(r[3]),
            y_end_cm=float(r[4]),
            occupancy=int(r[5]),
            blocking_probability=float(r[6]),
            was_blocked=bool(r[7]),
            heat_level=_heat_level(float(r[6]), int(r[5]), bool(r[7])),
        )
        for r in rows
    ]

    return CongestionLiveResponse(
        run_uuid=run_uuid,
        sim_time_s=sim_time_s,
        segments=segments,
    )


# ══════════════════════════════════════════════════════════════════════════════
# C3 — GET /warehouse/congestion/history?run_uuid={uuid}&segment={label}
# Full time-series for one aisle segment (sparkline + replay scrubber).
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/congestion/history", response_model=CongestionHistoryResponse)
async def get_congestion_history(
    db: AsyncDB,
    run_uuid: str = Query(..., description="UUID of the simulation run"),
    segment: str = Query(..., description="Aisle segment label, e.g. 'K-06'"),
) -> CongestionHistoryResponse:
    """
    Return the full time-series for one aisle segment.

    Used by the frontend sparkline and replay scrubber.
    """
    result = await db.execute(
        text(
            """
            SELECT cl.timestamp_sim,
                   cl.occupancy,
                   COALESCE(cl.blocking_probability, 0.0) AS blocking_probability
            FROM congestion_logs cl
            JOIN aisle_segments a ON cl.aisle_segment_id = a.id
            JOIN simulation_runs sr ON cl.simulation_run_id = sr.id
            WHERE sr.run_uuid = :uuid
              AND a.label      = :segment
            ORDER BY cl.timestamp_sim
            """
        ),
        {"uuid": run_uuid, "segment": segment},
    )
    rows = result.fetchall()

    history = [
        CongestionHistoryPoint(
            sim_time_s=float(r[0]),
            occupancy=int(r[1]),
            blocking_probability=float(r[2]),
        )
        for r in rows
    ]

    return CongestionHistoryResponse(segment_label=segment, history=history)


# ══════════════════════════════════════════════════════════════════════════════
# C4 — GET /warehouse/congestion/at?run_uuid={uuid}&t={sim_s}&window_s={s}
# Replay scrubber: reconstruct per-segment state at an arbitrary sim time.
# CongestionLogs are bulk-written post-run, so live WS streaming is empty for
# fast SimPy runs — this endpoint enables deterministic post-hoc replay.
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/congestion/at", response_model=CongestionReplayResponse)
async def get_congestion_at(
    db: AsyncDB,
    run_uuid: str = Query(..., description="UUID of the simulation run"),
    t: float = Query(..., ge=0.0, description="Sim time (s) to reconstruct"),
    window_s: float = Query(30.0, gt=0.0, description="Lookback window (s)"),
) -> CongestionReplayResponse:
    """
    Replay scrubber: for each aisle segment, return its most recent
    CongestionLog within [t - window_s, t]. Segments with no event in the
    window are omitted (they decay naturally as the scrubber advances).
    """
    run_id_row = await db.execute(
        text("SELECT id FROM simulation_runs WHERE run_uuid = :uuid"),
        {"uuid": run_uuid},
    )
    run_id_val = run_id_row.scalar_one_or_none()
    if run_id_val is None:
        raise HTTPException(status_code=404, detail=f"run_uuid '{run_uuid}' not found")
    run_id = int(run_id_val)

    duration_row = await db.execute(
        text(
            "SELECT COALESCE(MAX(timestamp_sim), 0.0) FROM congestion_logs "
            "WHERE simulation_run_id = :run_id"
        ),
        {"run_id": run_id},
    )
    total_duration_s = float(duration_row.scalar() or 0.0)

    result = await db.execute(
        text(
            """
            SELECT DISTINCT ON (a.label)
                a.label            AS segment_label,
                a.x_start_cm,
                a.y_start_cm,
                a.x_end_cm,
                a.y_end_cm,
                c.occupancy,
                COALESCE(c.blocking_probability, 0.0) AS blocking_probability,
                c.was_blocked
            FROM congestion_logs c
            JOIN aisle_segments a ON c.aisle_segment_id = a.id
            WHERE c.simulation_run_id = :run_id
              AND c.timestamp_sim BETWEEN :t_min AND :t
            ORDER BY a.label, c.timestamp_sim DESC
            """
        ),
        {"run_id": run_id, "t_min": max(0.0, t - window_s), "t": t},
    )
    segments = [
        CongestionSegment(
            segment_label=str(r[0]),
            x_start_cm=float(r[1]),
            y_start_cm=float(r[2]),
            x_end_cm=float(r[3]),
            y_end_cm=float(r[4]),
            occupancy=int(r[5]),
            blocking_probability=float(r[6]),
            was_blocked=bool(r[7]),
            heat_level=_heat_level(float(r[6]), int(r[5]), bool(r[7])),
        )
        for r in result.fetchall()
    ]

    return CongestionReplayResponse(
        run_uuid=run_uuid,
        sim_time_s=t,
        total_duration_s=total_duration_s,
        segments=segments,
    )


# ══════════════════════════════════════════════════════════════════════════════
# C5 — GET /warehouse/congestion/aggregate?run_uuid={uuid}
# Whole-run congestion footprint per segment (uuid-keyed variant of
# /warehouse/heatmap/{run_id}, consumed by the 3D aggregate heatmap view).
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/congestion/aggregate", response_model=CongestionAggregateResponse)
async def get_congestion_aggregate(
    db: AsyncDB,
    run_uuid: str = Query(..., description="UUID of the simulation run"),
) -> CongestionAggregateResponse:
    """
    Aggregate congestion_index per segment over the whole run:
    SUM(was_blocked) / COUNT(*). Empty segments list if no logs exist.
    """
    result = await db.execute(
        text(
            """
            SELECT a.label,
                   SUM(CASE WHEN cl.was_blocked THEN 1 ELSE 0 END) AS total_blocks,
                   COUNT(*)                                        AS total_picks
            FROM congestion_logs cl
            JOIN aisle_segments a ON cl.aisle_segment_id = a.id
            JOIN simulation_runs sr ON cl.simulation_run_id = sr.id
            WHERE sr.run_uuid = :uuid
            GROUP BY a.label
            ORDER BY a.label
            """
        ),
        {"uuid": run_uuid},
    )
    segments: list[AggregateSegment] = []
    for r in result.fetchall():
        total_blocks = int(r[1])
        total_picks = int(r[2])
        ci = total_blocks / total_picks if total_picks > 0 else 0.0
        segments.append(
            AggregateSegment(
                segment_label=str(r[0]),
                congestion_index=ci,
                total_blocks=total_blocks,
                total_picks=total_picks,
                heat_level="low" if ci < 0.10 else "medium" if ci < 0.25 else "high",
            )
        )

    return CongestionAggregateResponse(run_uuid=run_uuid, segments=segments)


# ══════════════════════════════════════════════════════════════════════════════
# C6 — GET /warehouse/routes/{run_uuid}/{operator_id}
# Picker trajectory waypoints for TubeGeometry route replay in Three.js.
# Returns HTTP 200 with empty waypoints array if no routes recorded yet.
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/routes/{run_uuid}", response_model=RouteOperatorsResponse)
async def list_route_operators(
    run_uuid: str,
    db: AsyncDB,
) -> RouteOperatorsResponse:
    """
    Return the distinct operator IDs that have recorded routes for this run.

    The frontend calls this first, then fetches each operator's waypoints —
    operator IDs are dataset-specific (e.g. 25–47), not a fixed 1–22 range.
    """
    result = await db.execute(
        text(
            """
            SELECT DISTINCT pr.operator_id
            FROM picker_routes pr
            JOIN simulation_runs sr ON pr.simulation_run_id = sr.id
            WHERE sr.run_uuid = :uuid
            ORDER BY pr.operator_id
            """
        ),
        {"uuid": run_uuid},
    )
    operator_ids = [int(r[0]) for r in result.fetchall()]
    return RouteOperatorsResponse(run_uuid=run_uuid, operator_ids=operator_ids)


@router.get("/routes/{run_uuid}/{operator_id}", response_model=PickerRouteResponse)
async def get_picker_route(
    run_uuid: str,
    operator_id: int,
    db: AsyncDB,
) -> PickerRouteResponse:
    """
    Return picker trajectory waypoints for route replay in Three.js TubeGeometry.

    Always returns HTTP 200 — empty waypoints array if no routes recorded yet
    (not 404).  Frontend polls this until waypoints are populated.
    """
    result = await db.execute(
        text(
            """
            SELECT pr.waypoint_order, pr.x_cm, pr.y_cm, pr.z_cm,
                   pr.sim_time_s, pr.event_type
            FROM picker_routes pr
            JOIN simulation_runs sr ON pr.simulation_run_id = sr.id
            WHERE sr.run_uuid    = :uuid
              AND pr.operator_id = :op_id
            ORDER BY pr.waypoint_order
            """
        ),
        {"uuid": run_uuid, "op_id": operator_id},
    )
    rows = result.fetchall()

    waypoints = [
        PickerWaypoint(
            order=int(r[0]),
            x_cm=float(r[1]),
            y_cm=float(r[2]),
            z_cm=float(r[3]),
            sim_time_s=float(r[4]),
            event_type=str(r[5]) if r[5] else None,
        )
        for r in rows
    ]

    return PickerRouteResponse(operator_id=operator_id, waypoints=waypoints)


# ══════════════════════════════════════════════════════════════════════════════
# C7 — GET /warehouse/storage_locations?search={query}&rack_id={rack_id}
# Supports the frontend item-search box and LOD cell materialisation.
# At least one of search or rack_id must be provided.
# slot_width_cm is a physical cell width, not the full rack-row span.
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/storage_locations", response_model=StorageLocationSearchResponse)
async def get_storage_locations(
    db: AsyncDB,
    search: str | None = Query(None, description="Fuzzy match on location label, e.g. 'A-14-11'"),
    rack_id: str | None = Query(None, description="Return all locations for this rack_id"),
) -> StorageLocationSearchResponse:
    """
    Search storage locations by label (fuzzy) or retrieve all for a rack pair.

    At least one parameter must be supplied.
    Returns up to 10 results for search queries.
    slot_width_cm is 16 cm for lower divided slots and 32 cm for upper bays.
    """
    if not search and not rack_id:
        raise HTTPException(
            status_code=400,
            detail="At least one of 'search' or 'rack_id' must be provided",
        )

    results: list[StorageLocationResult] = []

    if rack_id:
        # Return all storage_locations belonging to this rack pair.
        # A rack pair's X range is [x_center − x_span/2, x_center + x_span/2];
        # its Y range is [y_front, y_back].  We join rack_geometry to filter.
        rack_result = await db.execute(
            text(
                """
                SELECT sl.original_location, sl.x_cm, sl.y_cm, sl.z_cm
                FROM storage_locations sl
                JOIN rack_geometry rg ON (
                    sl.x_cm BETWEEN rg.x_center_cm - rg.x_span_cm / 2.0 - 2
                                AND rg.x_center_cm + rg.x_span_cm / 2.0 + 2
                    AND sl.y_cm BETWEEN LEAST(rg.y_front_cm, rg.y_back_cm) - 2
                                    AND GREATEST(rg.y_front_cm, rg.y_back_cm) + 2
                )
                WHERE rg.rack_id = :rack_id
                ORDER BY sl.z_cm, sl.x_cm, sl.y_cm
                """
            ),
            {"rack_id": rack_id},
        )
        for r in rack_result.fetchall():
            label = str(r[0])
            z_level = int(float(r[3]))
            slot_w = _slot_width_for_level(z_level)
            # Parse zone/aisle from label e.g. "A-14-11" → zone="A", aisle="14"
            parts = label.split("-")
            zone_str  = parts[0] if len(parts) >= 1 else None
            aisle_str = parts[1] if len(parts) >= 2 else None
            results.append(StorageLocationResult(
                label=label,
                x_cm=float(r[1]),
                y_cm=float(r[2]),
                z_level=z_level,
                zone=zone_str,
                aisle=aisle_str,
                rack_id=rack_id,
                x_span_cm=_STORAGE_BAY_WIDTH_CM,
                slot_width_cm=round(slot_w, 2),
            ))

    else:
        # Fuzzy search by label (ILIKE with leading wildcard for substring match)
        search_pattern = f"%{search}%"
        search_result = await db.execute(
            text(
                """
                SELECT sl.original_location, sl.x_cm, sl.y_cm, sl.z_cm,
                       rg.rack_id
                FROM storage_locations sl
                LEFT JOIN rack_geometry rg ON (
                    sl.x_cm BETWEEN rg.x_center_cm - rg.x_span_cm / 2.0 - 2
                                AND rg.x_center_cm + rg.x_span_cm / 2.0 + 2
                    AND sl.y_cm BETWEEN LEAST(rg.y_front_cm, rg.y_back_cm) - 2
                                    AND GREATEST(rg.y_front_cm, rg.y_back_cm) + 2
                )
                WHERE sl.original_location ILIKE :pattern
                ORDER BY sl.original_location
                LIMIT 10
                """
            ),
            {"pattern": search_pattern},
        )
        for r in search_result.fetchall():
            label = str(r[0])
            z_level = int(float(r[3]))
            slot_w = _slot_width_for_level(z_level)
            parts = label.split("-")
            zone_str  = parts[0] if len(parts) >= 1 else None
            aisle_str = parts[1] if len(parts) >= 2 else None
            results.append(StorageLocationResult(
                label=label,
                x_cm=float(r[1]),
                y_cm=float(r[2]),
                z_level=z_level,
                zone=zone_str,
                aisle=aisle_str,
                rack_id=str(r[4]) if r[4] else None,
                x_span_cm=_STORAGE_BAY_WIDTH_CM,
                slot_width_cm=round(slot_w, 2),
            ))

    return StorageLocationSearchResponse(results=results)


# ══════════════════════════════════════════════════════════════════════════════
# C8 — GET /warehouse/inventory
# Per-cell SKU snapshot for 3D box rendering (InstancedMesh).
# Full load (~2,292 rows) on page load; per-rack refresh after pick events.
#
# Loading strategy:
#   • No rack_id → full snapshot (~60–80 KB gzipped).  Call once at page load.
#   • With rack_id → ~88–92 rows for that rack.  Call after simulation pick
#     events to refresh only the affected rack's InstancedMesh instances.
#
# The `racks[]` summary provides per-rack fill_ratio for the LOD heatmap at
# zoom-out; `items[]` provides individual cell data for zoom-in rendering.
# Capacity per rack: 4 levels × ~23 locations = 92 slots.
# ══════════════════════════════════════════════════════════════════════════════

_RACK_CAPACITY = 92  # 4 shelf levels × ~23 column positions per rack group


@router.get(
    "/inventory",
    response_model=InventorySnapshotResponse,
    summary="Inventory Snapshot — stored boxes by storage policy and scenario",
    tags=["warehouse"],
)
async def get_inventory_snapshot(
    db: AsyncDB,
    storage_type: str = Query(
        ...,
        description="Storage policy: 'class_based' or 'random'. Required.",
    ),
    scenario_index: int | None = Query(
        default=None,
        ge=0,
        le=17,
        description="Which of the 18 storage scenarios to load (0-based). Omit to return all.",
    ),
    rack_id: str | None = Query(
        default=None,
        description=(
            "Optional. Filter by rack group ID "
            "(e.g. 'rack_A-24_B-23_y0_left'). "
            "Omit to return all ~2,292 locations. "
            "Use for targeted refresh after a pick event during simulation."
        ),
    ),
) -> InventorySnapshotResponse:
    """
    Returns InventoryCell rows for the given storage policy + scenario.

    - No rack_id: returns full warehouse inventory (~2,292 rows). Call once on
      page load.
    - With rack_id: returns ~92 rows for that rack only. Call after pick events
      to refresh only that rack's InstancedMesh instances.

    Joins storage_locations to resolve cell_id.  Aggregates per-rack fill_ratio
    for the frontend LOD heatmap.
    """
    if storage_type is not None and storage_type not in {"class_based", "random"}:
        raise HTTPException(
            status_code=422,
            detail="storage_type must be 'class_based' or 'random'",
        )

    # ── Query inventory_cells JOIN storage_locations ───────────────────────────
    sql = """
        SELECT
            ic.id,
            ic.rack_id,
            ic.sku,
            ic.is_front,
            ic.scenario_index,
            ic.z_level,
            ic.status,
            ic.quantity,
            ic.weight_kg,
            ic.batch_id,
            ic.abc_class,
            ic.storage_type,
            sl.original_location  AS cell_id,
            (
                DENSE_RANK() OVER (
                    PARTITION BY ic.rack_id, ic.is_front
                    ORDER BY sl.x_cm        -- index 0 = lowest x_cm (near LC corridor, e.g. A-24-13)
                                            -- index 17 = highest x_cm (near CC corridor, e.g. A-14-11)
                ) - 1
            )::int                AS slot_index
        FROM inventory_cells ic
        JOIN storage_locations sl ON ic.location_id = sl.id
        WHERE ic.status != 'empty'
    """
    params: dict = {}
    if storage_type is not None:
        sql += "  AND ic.storage_type = :storage_type\n"
        params["storage_type"] = storage_type
    if scenario_index is not None:
        sql += "  AND ic.scenario_index = :scenario_index\n"
        params["scenario_index"] = scenario_index
    if rack_id:
        sql += "  AND ic.rack_id = :rack_id\n"
        params["rack_id"] = rack_id

    sql += "ORDER BY ic.rack_id, ic.is_front, sl.x_cm, ic.z_level"

    result = await db.execute(text(sql), params)
    rows = result.fetchall()

    # ── Build items list ───────────────────────────────────────────────────────
    items: list[InventoryItem] = []
    rack_counts: dict[str, int] = {}

    for row in rows:
        (
            _id,
            r_rack_id,
            sku,
            is_front,
            sc_index,
            z_level,
            status,
            quantity,
            weight_kg,
            batch_id,
            abc_class,
            st,
            cell_id,
            slot_index,
        ) = row

        items.append(
            InventoryItem(
                cell_id=str(cell_id),
                rack_id=str(r_rack_id) if r_rack_id else None,
                sku=str(sku),
                is_front=bool(is_front),
                scenario_index=int(sc_index),
                z_level=int(z_level),
                slot_index=int(slot_index),
                status=str(status),
                quantity=float(quantity),
                metadata=InventoryItemMetadata(
                    weight=f"{float(weight_kg):.2f}kg" if weight_kg is not None else None,
                    batch_id=str(batch_id) if batch_id else None,
                    abc_class=str(abc_class) if abc_class else None,
                    storage_type=str(st),
                ),
            )
        )

        if r_rack_id:
            rack_key = str(r_rack_id)
            rack_counts[rack_key] = rack_counts.get(rack_key, 0) + 1

    # ── Build per-rack summary for FE LOD heatmap ─────────────────────────────
    rack_summaries: list[RackSummary] = [
        RackSummary(
            rack_id=rid,
            item_count=count,
            fill_ratio=round(count / _RACK_CAPACITY, 3),
        )
        for rid, count in sorted(rack_counts.items())
    ]

    return InventorySnapshotResponse(
        storage_type=storage_type,
        scenario_index=scenario_index,
        rack_filter=rack_id,
        total_items=len(items),
        racks=rack_summaries,
        items=items,
    )
