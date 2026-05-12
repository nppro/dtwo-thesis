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
    AisleHeatmapEntry,
    CongestionHistoryPoint,
    CongestionHistoryResponse,
    CongestionLiveResponse,
    CongestionSegment,
    CorridorDescriptor,
    PickerRouteResponse,
    PickerWaypoint,
    RackDescriptor,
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

def _heat_level(blocking_prob: float) -> str:
    if blocking_prob < 0.3:
        return "low"
    if blocking_prob < 0.7:
        return "medium"
    return "high"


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
            heat_level=_heat_level(float(r[6])),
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
# C6 — GET /warehouse/routes/{run_uuid}/{operator_id}
# Picker trajectory waypoints for TubeGeometry route replay in Three.js.
# Returns HTTP 200 with empty waypoints array if no routes recorded yet.
# ══════════════════════════════════════════════════════════════════════════════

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
