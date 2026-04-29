"""
DTWO API — Warehouse Routes (S10)
===================================
GET /warehouse/graph               — serialised graph (nodes + edges)
GET /warehouse/heatmap/{run_id}    — congestion heatmap for a simulation run
"""
from __future__ import annotations

import networkx as nx
from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import text

from api.deps import AsyncDB, CachedGraph
from api.schemas import (
    AisleHeatmapEntry,
    WarehouseEdge,
    WarehouseGraphResponse,
    WarehouseHeatmapResponse,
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
