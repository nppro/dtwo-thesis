"""
DTWO API — Warehouse Routes (S10, S15c)
=========================================
GET /warehouse/graph               — serialised graph (nodes + edges)
GET /warehouse/cells               — per-level shelf cell bounding boxes (Three.js)
GET /warehouse/cells/{z_level}     — shelf cells for a single vertical level (1–4)
GET /warehouse/heatmap/{run_id}    — congestion heatmap for a simulation run
"""
from __future__ import annotations

import networkx as nx
from fastapi import APIRouter, HTTPException, Query, Response
from sqlalchemy import text

from api.deps import AsyncDB, CachedGraph
from api.schemas import (
    AisleHeatmapEntry,
    CellsMetaSchema,
    NavWaypointSchema,
    ShelfCellSchema,
    WarehouseCellsResponse,
    WarehouseEdge,
    WarehouseGraphResponse,
    WarehouseHeatmapResponse,
    WarehouseLevelCellsResponse,
    WarehouseNode,
)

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


@router.get("/cells", response_model=WarehouseCellsResponse)
async def get_warehouse_cells(
    db: AsyncDB,
    response: Response,
) -> WarehouseCellsResponse:
    """
    Return per-level shelf cell coordinates for Three.js InstancedMesh rendering.

    Reads from the shelf_cells table (populated once by ingest PASS 6).
    Returns ~400KB of JSON. Cache header: max-age=3600 (layout is static).

    Returns 503 if shelf_cells table is empty (ingest PASS 6 not yet run).
    """
    result = await db.execute(
        text(
            "SELECT z_level, x1_cm, y1_cm, x2_cm, y2_cm "
            "FROM shelf_cells "
            "ORDER BY z_level, y1_cm, x1_cm"
        )
    )
    rows = result.fetchall()

    if not rows:
        raise HTTPException(
            status_code=503,
            detail=(
                "shelf_cells table is empty — run ingest PASS 6: "
                "`docker compose run db_init` or `python scripts/ingest.py`"
            ),
        )

    # Group by level
    cells: dict[str, list[ShelfCellSchema]] = {"1": [], "2": [], "3": [], "4": []}
    for z_level, x1, y1, x2, y2 in rows:
        key = str(int(z_level))
        if key in cells:
            cells[key].append(ShelfCellSchema(x1=x1, y1=y1, x2=x2, y2=y2))

    # Nav waypoints
    wp_result = await db.execute(
        text("SELECT label, x_cm, y_cm, corridor FROM nav_waypoints ORDER BY label")
    )
    waypoints = [
        NavWaypointSchema(label=row[0], x=float(row[1]), y=float(row[2]), corridor=row[3])
        for row in wp_result.fetchall()
    ]

    if not waypoints:
        raise HTTPException(
            status_code=503,
            detail=(
                "nav_waypoints table is empty — run ingest PASS 5: "
                "`docker compose run db_init`"
            ),
        )

    # Static cache — warehouse layout never changes at runtime
    response.headers["Cache-Control"] = "public, max-age=3600"

    return WarehouseCellsResponse(
        meta=CellsMetaSchema(
            wh_x_range=(86.0, 666.0),
            wh_y_range=(0.0, 1440.0),
            level_heights_cm={"1": 0.0, "2": 30.0, "3": 60.0, "4": 90.0},
            shelf_height_cm=25.0,
        ),
        cells=cells,
        waypoints=waypoints,
    )


_VALID_Z_LEVELS = {1, 2, 3, 4}


@router.get("/cells/{z_level}", response_model=WarehouseLevelCellsResponse)
async def get_warehouse_cells_by_level(
    z_level: int,
    db: AsyncDB,
    response: Response,
) -> WarehouseLevelCellsResponse:
    """
    Return shelf cells for a single vertical level.

    z_level ∈ {1, 2, 3, 4} — corresponds to Layout_Z{n}.0.svg:
      1 → ground level (~0 cm)
      2 → second shelf (~30 cm)
      3 → third shelf  (~60 cm)
      4 → top shelf    (~90 cm)

    Returns 404 for z_level outside {1,2,3,4}.
    Returns 503 if the requested level has no rows (ingest PASS 6 not yet run).
    """
    if z_level not in _VALID_Z_LEVELS:
        raise HTTPException(
            status_code=404,
            detail=f"z_level={z_level} not found — valid levels are {{1, 2, 3, 4}}",
        )

    result = await db.execute(
        text(
            "SELECT x1_cm, y1_cm, x2_cm, y2_cm "
            "FROM shelf_cells "
            "WHERE z_level = :z_level "
            "ORDER BY y1_cm, x1_cm"
        ),
        {"z_level": z_level},
    )
    rows = result.fetchall()

    if not rows:
        raise HTTPException(
            status_code=503,
            detail=(
                f"shelf_cells has no rows for z_level={z_level} — "
                "run ingest PASS 6: `python -m scripts.ingest`"
            ),
        )

    cells = [ShelfCellSchema(x1=x1, y1=y1, x2=x2, y2=y2) for x1, y1, x2, y2 in rows]

    wp_result = await db.execute(
        text("SELECT label, x_cm, y_cm, corridor FROM nav_waypoints ORDER BY label")
    )
    waypoints = [
        NavWaypointSchema(label=row[0], x=float(row[1]), y=float(row[2]), corridor=row[3])
        for row in wp_result.fetchall()
    ]

    level_heights = {1: 0.0, 2: 30.0, 3: 60.0, 4: 90.0}
    response.headers["Cache-Control"] = "public, max-age=3600"

    return WarehouseLevelCellsResponse(
        z_level=z_level,
        n_cells=len(cells),
        cells=cells,
        meta=CellsMetaSchema(
            wh_x_range=(86.0, 666.0),
            wh_y_range=(0.0, 1440.0),
            level_heights_cm={str(k): v for k, v in level_heights.items()},
            shelf_height_cm=25.0,
        ),
        waypoints=waypoints,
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
