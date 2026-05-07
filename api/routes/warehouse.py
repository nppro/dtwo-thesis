"""
DTWO API — Warehouse Routes (S10, S15c, S16)
=============================================
GET /warehouse/graph               — serialised graph (nodes + edges)
GET /warehouse/layouts             — available layout catalogue (for selectbox)
GET /warehouse/cells               — per-level shelf cell bounding boxes (Three.js)
GET /warehouse/cells/{z_level}     — shelf cells for a single vertical level (1–4)
GET /warehouse/heatmap/{run_id}    — congestion heatmap for a simulation run
GET /warehouse/scene               — Layer 1 static 3D scene geometry (S16)
GET /warehouse/scene/status        — Layer 2 wave occupancy snapshot (S16)
"""
from __future__ import annotations

import networkx as nx
from fastapi import APIRouter, HTTPException, Query, Response
from sqlalchemy import text

from api.deps import AsyncDB, CachedGraph
from api.schemas import (
    AisleHeatmapEntry,
    CellsMetaSchema,
    CellStatusItem,
    NavWaypointSchema,
    SceneAisleSegment,
    SceneBounds,
    SceneCamera,
    SceneCellItem,
    SceneCorridor,
    SceneCorridorWaypoint,
    SceneShelfRow,
    ShelfCellSchema,
    WarehouseCellsResponse,
    WarehouseEdge,
    WarehouseGraphResponse,
    WarehouseHeatmapResponse,
    WarehouseLayoutItem,
    WarehouseLayoutsResponse,
    WarehouseLevelCellsResponse,
    WarehouseNode,
    WarehouseSceneResponse,
    WaveStatusResponse,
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


_LEVEL_META = {
    1: {"label": "Level 1 — Ground",  "height_cm": 0.0},
    2: {"label": "Level 2 — Shelf 2", "height_cm": 30.0},
    3: {"label": "Level 3 — Shelf 3", "height_cm": 60.0},
    4: {"label": "Level 4 — Top",     "height_cm": 90.0},
}


@router.get("/layouts", response_model=WarehouseLayoutsResponse)
async def get_warehouse_layouts(
    db: AsyncDB,
    response: Response,
) -> WarehouseLayoutsResponse:
    """
    Return the catalogue of available warehouse layouts for the frontend selectbox.

    Queries shelf_cells grouped by z_level to get live cell counts.
    Returns 503 if no layouts have been ingested yet (ingest PASS 6 not run).

    Example response:
        {
          "layouts": [
            {"z_level": 1, "label": "Level 1 — Ground",  "height_cm": 0.0,  "n_cells": 846},
            {"z_level": 2, "label": "Level 2 — Shelf 2", "height_cm": 30.0, "n_cells": 846},
            {"z_level": 3, "label": "Level 3 — Shelf 3", "height_cm": 60.0, "n_cells": 301},
            {"z_level": 4, "label": "Level 4 — Top",     "height_cm": 90.0, "n_cells": 299}
          ]
        }
    """
    result = await db.execute(
        text(
            "SELECT z_level, COUNT(*) AS n_cells "
            "FROM shelf_cells "
            "GROUP BY z_level "
            "ORDER BY z_level"
        )
    )
    rows = result.fetchall()

    if not rows:
        raise HTTPException(
            status_code=503,
            detail=(
                "No warehouse layouts found — run ingest PASS 6: "
                "`python -m scripts.ingest`"
            ),
        )

    layouts = [
        WarehouseLayoutItem(
            z_level=int(z_level),
            label=_LEVEL_META[int(z_level)]["label"],
            height_cm=_LEVEL_META[int(z_level)]["height_cm"],
            n_cells=int(n_cells),
        )
        for z_level, n_cells in rows
        if int(z_level) in _LEVEL_META
    ]

    response.headers["Cache-Control"] = "public, max-age=3600"
    return WarehouseLayoutsResponse(layouts=layouts)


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


# ══════════════════════════════════════════════════════════════════════════════
# Layer 1 — Static 3D Scene  (S16)
# ══════════════════════════════════════════════════════════════════════════════

_CORRIDOR_LABELS = {
    "LC": "Left Corridor",
    "CC": "Centre Corridor",
    "RC": "Right Corridor",
}
_LEVEL_HEIGHTS   = {1: 0.0, 2: 30.0, 3: 60.0, 4: 90.0}
_SHELF_HEIGHT_CM = 25.0

# Warehouse bounds — authoritative, derived from Storage_Location.csv + SVG
_BOUNDS = SceneBounds(
    x_min=86.0,  x_max=666.0,
    y_min=0.0,   y_max=1440.0,
    z_min=0.0,   z_max=115.0,
    center_x=376.0, center_y=720.0,
)


@router.get("/scene", response_model=WarehouseSceneResponse)
async def get_warehouse_scene(
    db: AsyncDB,
    response: Response,
) -> WarehouseSceneResponse:
    """
    Return complete static Layer 1 geometry for Three.js / R3F rendering.

    Aggregates shelf_cells, storage_locations, nav_waypoints, aisle_segments
    into a single scene payload (~800 KB).
    Cache-Control: public, max-age=3600 — recomputed only after ingest re-run.

    Returns 503 if shelf_cells or nav_waypoints are empty.

    Three.js coordinate mapping (document in R3F scene component):
      Three.js x = warehouse x_cm
      Three.js y = cz  (height above floor)
      Three.js z = warehouse y_cm  (depth — note axis swap)
    """
    # ── 1. Shelf rows (aisle × z_level bounding boxes) ────────────────────────
    shelf_row_result = await db.execute(text("""
        SELECT
            split_part(original_location, '-', 1)  AS zone,
            split_part(original_location, '-', 2)  AS aisle_id,
            z_cm::int                              AS z_level,
            MIN(x_cm) AS x_min, MAX(x_cm) AS x_max,
            MIN(y_cm) AS y_min, MAX(y_cm) AS y_max,
            COUNT(*)  AS n_locations
        FROM storage_locations
        GROUP BY zone, aisle_id, z_level
        ORDER BY aisle_id, z_level
    """))
    shelf_rows = [
        SceneShelfRow(
            aisle_id    = row[1],
            zone        = row[0],
            z_level     = row[2],
            x_min       = float(row[3]),
            x_max       = float(row[4]),
            y_min       = float(row[5]),
            y_max       = float(row[6]),
            height_cm   = _LEVEL_HEIGHTS.get(row[2], 0.0),
            n_locations = int(row[7]),
        )
        for row in shelf_row_result.fetchall()
    ]

    # ── 2. Shelf cells with pre-computed centres ───────────────────────────────
    # DISTINCT ON guarantees exactly one row per shelf cell.
    # The ±1 cm tolerance in the JOIN can match a storage location to multiple
    # adjacent cells; without DISTINCT ON the payload is inflated (~8% extra rows),
    # causing duplicate overlapping boxes in the InstancedMesh.
    # NULLS LAST keeps the first non-null original_location when multiple match.
    cells_result = await db.execute(text("""
        SELECT DISTINCT ON (sc.z_level, sc.x1_cm, sc.y1_cm, sc.x2_cm, sc.y2_cm)
               sc.z_level, sc.x1_cm, sc.y1_cm, sc.x2_cm, sc.y2_cm,
               sl.original_location
        FROM shelf_cells sc
        LEFT JOIN storage_locations sl
            ON sl.x_cm BETWEEN sc.x1_cm - 1 AND sc.x2_cm + 1
           AND sl.y_cm BETWEEN sc.y1_cm - 1 AND sc.y2_cm + 1
           AND sl.z_cm = sc.z_level
        ORDER BY sc.z_level, sc.x1_cm, sc.y1_cm, sc.x2_cm, sc.y2_cm,
                 sl.original_location NULLS LAST
    """))
    cells: dict[str, list[SceneCellItem]] = {"1": [], "2": [], "3": [], "4": []}
    for z_level, x1, y1, x2, y2, loc_id in cells_result.fetchall():
        key = str(int(z_level))
        if key in cells:
            cells[key].append(SceneCellItem(
                loc_id = loc_id,
                cx     = round((float(x1) + float(x2)) / 2, 2),
                cy     = round((float(y1) + float(y2)) / 2, 2),
                cz     = _LEVEL_HEIGHTS.get(int(z_level), 0.0),
                width  = round(float(x2) - float(x1), 2),
                depth  = round(float(y2) - float(y1), 2),
                height = _SHELF_HEIGHT_CM,
            ))

    if not any(cells.values()):
        raise HTTPException(
            status_code=503,
            detail="shelf_cells table empty — run ingest PASS 6",
        )

    # ── 3. Corridors from nav_waypoints ───────────────────────────────────────
    wp_result = await db.execute(text("""
        SELECT corridor, label, x_cm, y_cm
        FROM nav_waypoints
        ORDER BY corridor, y_cm
    """))
    corridor_map: dict[str, list[SceneCorridorWaypoint]] = {}
    for corridor, label, x, y in wp_result.fetchall():
        corridor_map.setdefault(corridor, []).append(
            SceneCorridorWaypoint(label=label, x=float(x), y=float(y))
        )

    if not corridor_map:
        raise HTTPException(
            status_code=503,
            detail="nav_waypoints table empty — run ingest PASS 5",
        )

    corridors = [
        SceneCorridor(
            corridor_id = cid,
            label       = _CORRIDOR_LABELS.get(cid, cid),
            x_approx    = round(sum(wp.x for wp in wps) / len(wps), 1),
            waypoints   = wps,
        )
        for cid, wps in sorted(corridor_map.items())
    ]

    # ── 4. Aisle segments (from table or derived from shelf_rows) ─────────────
    seg_result = await db.execute(text("""
        SELECT label, x_start_cm, y_start_cm, x_end_cm, y_end_cm, capacity
        FROM aisle_segments
        ORDER BY label
    """))
    seg_rows = seg_result.fetchall()

    if seg_rows:
        aisle_segments = [
            SceneAisleSegment(
                label    = row[0],
                x_start  = float(row[1]),
                y_start  = float(row[2]),
                x_end    = float(row[3]),
                y_end    = float(row[4]),
                capacity = int(row[5]),
            )
            for row in seg_rows
        ]
    else:
        # Derive one centre-line segment per aisle from shelf_rows
        aisle_map: dict[str, SceneShelfRow] = {}
        for sr in shelf_rows:
            key = sr.aisle_id
            if key not in aisle_map:
                aisle_map[key] = sr
            else:
                existing = aisle_map[key]
                aisle_map[key] = existing.model_copy(update={
                    "y_min": min(existing.y_min, sr.y_min),
                    "y_max": max(existing.y_max, sr.y_max),
                })
        aisle_segments = [
            SceneAisleSegment(
                label    = f"aisle-{aid}",
                x_start  = round((sr.x_min + sr.x_max) / 2, 1),
                y_start  = sr.y_min,
                x_end    = round((sr.x_min + sr.x_max) / 2, 1),
                y_end    = sr.y_max,
                capacity = 1,
            )
            for aid, sr in sorted(aisle_map.items())
        ]

    # ── 5. Camera ─────────────────────────────────────────────────────────────
    camera = SceneCamera(
        position = (376.0, 1152.0, 1584.0),   # cx, depth*0.8, depth*1.1
        target   = (376.0, 0.0,   720.0),
        fov      = 45.0,
        near     = 1.0,
        far      = 5000.0,
    )

    response.headers["Cache-Control"] = "public, max-age=3600"
    return WarehouseSceneResponse(
        bounds          = _BOUNDS,
        camera          = camera,
        shelf_rows      = shelf_rows,
        cells           = cells,
        corridors       = corridors,
        aisle_segments  = aisle_segments,
    )


# ══════════════════════════════════════════════════════════════════════════════
# Layer 2 — Wave Occupancy Snapshot  (S16)
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/scene/status", response_model=WaveStatusResponse)
async def get_wave_cell_status(
    wave_id: int,
    db: AsyncDB,
) -> WaveStatusResponse:
    """
    Return occupancy status of all storage locations for a given wave.

    Occupied = the location appears in wave_assignments for this wave_id.
    wave_id here is the wave_number column in picking_waves (not the PK).

    Returns 404 if the wave_id does not exist in picking_waves.
    """
    # Verify wave exists by wave_number
    wave_check = await db.execute(
        text("SELECT id FROM picking_waves WHERE wave_number = :wn"),
        {"wn": wave_id},
    )
    if not wave_check.fetchone():
        raise HTTPException(
            status_code=404,
            detail=f"wave_id={wave_id} not found in picking_waves",
        )

    result = await db.execute(
        text("""
            SELECT
                sl.original_location,
                sl.x_cm,
                sl.y_cm,
                sl.z_cm::int AS z_level,
                CASE WHEN wa.id IS NOT NULL THEN 'occupied' ELSE 'empty' END AS status
            FROM storage_locations sl
            LEFT JOIN picking_waves pw ON pw.wave_number = :wave_id
            LEFT JOIN wave_assignments wa
                ON wa.location_id = sl.id
               AND wa.wave_id = pw.id
            ORDER BY sl.z_cm, sl.y_cm, sl.x_cm
        """),
        {"wave_id": wave_id},
    )
    rows = result.fetchall()

    cell_items = [
        CellStatusItem(
            loc_id  = row[0],
            x       = float(row[1]),
            y       = float(row[2]),
            z_level = int(row[3]),
            status  = row[4],
        )
        for row in rows
    ]

    occupied = sum(1 for c in cell_items if c.status == "occupied")
    return WaveStatusResponse(
        wave_id     = wave_id,
        total_cells = len(cell_items),
        occupied    = occupied,
        empty       = len(cell_items) - occupied,
        cells       = cell_items,
    )
