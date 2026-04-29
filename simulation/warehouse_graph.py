"""
DTWO Warehouse Layout Graph
============================
Builds a weighted undirected NetworkX graph of the warehouse.

Node types:
  "loc"  — storage location node (id = original_location string)
  "nav"  — navigation waypoint node (id = label, e.g. "LC-01")

Edge weights: Euclidean distance in centimetres.

Corridor structure (from Support_Points_Navigation.csv):
  LC (Left Corridor)   x ≈ 66  cm — runs along y-axis
  CC (Center Corridor) x ≈ 403 cm — runs along y-axis
  RC (Right Corridor)  x ≈ 686 cm — runs along y-axis

Aisles connect to corridors by linking each aisle's leftmost and
rightmost locations to the nearest corridor waypoints on each side.

Note: Support_Points_Navigation.csv uses \\r-only line endings (old Mac
format). The CSV tuples are 3-element: (x, y, z). Parsed accordingly.
"""
from __future__ import annotations

import ast
import math
import logging
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING

import networkx as nx
import pandas as pd

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

logger = logging.getLogger("dtwo.graph")

# Corridor x-coordinates (cm) — confirmed from Support_Points_Navigation.csv
LC_X = 66.0
CC_X = 403.0
RC_X = 686.0

WALK_SPEED_CM_S = 120.0   # 1.2 m/s — standard warehouse picker speed


def _euclidean(x1: float, y1: float, x2: float, y2: float) -> float:
    return math.sqrt((x2 - x1) ** 2 + (y2 - y1) ** 2)


def load_nav_waypoints(nav_csv_path: Path) -> dict[str, tuple[float, float]]:
    """
    Parse Support_Points_Navigation.csv → {label: (x_cm, y_cm)}.
    File uses \\r-only line endings; all 44 waypoints on one "line"
    when read with default settings.
    CSV format: points_specified;labels
    Tuples are 3-element: (x, y, z) — we use x and y only.
    """
    # Read raw bytes and split on \\r — most reliable approach
    raw = nav_csv_path.read_bytes().decode("utf-8-sig")
    lines = [l.strip() for l in raw.split("\r") if l.strip()]

    if len(lines) < 2:
        raise ValueError(
            f"Could not parse {nav_csv_path}: only {len(lines)} lines after \\r split"
        )

    waypoints: dict[str, tuple[float, float]] = {}
    for line in lines[1:]:  # skip header
        if ";" not in line:
            continue
        parts = line.split(";", 1)
        point_str = parts[0].strip()
        label     = parts[1].strip()
        try:
            coords = ast.literal_eval(point_str)
            # coords is a 3-tuple: (x, y, z)
            waypoints[label] = (float(coords[0]), float(coords[1]))
        except (ValueError, SyntaxError) as exc:
            logger.warning(f"Could not parse waypoint line {repr(line)}: {exc}")

    logger.info(f"Loaded {len(waypoints)} navigation waypoints")
    return waypoints


def _load_nav_waypoints_from_db(session: "Session") -> dict[str, tuple[float, float]]:
    """Load navigation waypoints from nav_waypoints table.

    Returns {label: (x_cm, y_cm)}.
    Raises RuntimeError if the table is empty (ingest hasn't run yet).
    """
    from db.models import NavigationWaypoint
    rows = session.query(NavigationWaypoint).all()
    if not rows:
        raise RuntimeError(
            "nav_waypoints table is empty — run 'python -m scripts.ingest' first."
        )
    return {row.label: (row.x_cm, row.y_cm) for row in rows}


def build_graph(
    session: "Session",
) -> nx.Graph:
    """
    Build and return the warehouse layout graph.

    Steps:
    1. Load all storage locations from DB as "loc" nodes
    2. Load navigation waypoints from DB as "nav" nodes
    3. Connect consecutive locations within each aisle (sorted by y_cm)
    4. Connect each aisle's ends to nearest corridor waypoints
    5. Connect corridor waypoints sequentially along each corridor

    Note: nav_waypoints must be populated first via scripts/ingest.py.
    No CSV file is required at runtime.
    """
    from db.models import StorageLocation

    G = nx.Graph()

    # ── Step 1: storage location nodes ─────────────────────
    locs = session.query(StorageLocation).all()
    for loc in locs:
        G.add_node(
            loc.original_location,
            node_type="loc",
            x=loc.x_cm,
            y=loc.y_cm,
            z=loc.z_cm,
            loc_id=loc.id,
        )

    # ── Step 2: navigation waypoint nodes (from DB) ────────
    waypoints = _load_nav_waypoints_from_db(session)
    for label, (x, y) in waypoints.items():
        G.add_node(label, node_type="nav", x=x, y=y, z=1.0)

    # ── Step 3: connect locations within each aisle ────────
    # Group by aisle label (e.g. "A-14")
    aisle_groups: dict[str, list] = defaultdict(list)
    for loc in locs:
        parts = loc.original_location.rsplit("-", 1)
        aisle_label = parts[0]
        aisle_groups[aisle_label].append(loc)

    for aisle_label, aisle_locs in aisle_groups.items():
        # Sort by y_cm within the aisle (positions along the aisle)
        aisle_locs.sort(key=lambda l: l.y_cm)
        for i in range(len(aisle_locs) - 1):
            a = aisle_locs[i]
            b = aisle_locs[i + 1]
            dist = _euclidean(a.x_cm, a.y_cm, b.x_cm, b.y_cm)
            G.add_edge(
                a.original_location,
                b.original_location,
                weight=dist,
                edge_type="aisle",
            )

    # ── Step 4: connect each aisle's ends to corridor waypoints ──
    for aisle_label, aisle_locs in aisle_groups.items():
        aisle_locs.sort(key=lambda l: l.y_cm)
        bottom_loc = aisle_locs[0]
        top_loc    = aisle_locs[-1]

        for endpoint_loc in [bottom_loc, top_loc]:
            # Find nearest "nav" node by Euclidean distance
            best_nav  = None
            best_dist = float("inf")
            for nav_label, (nav_x, nav_y) in waypoints.items():
                d = _euclidean(
                    endpoint_loc.x_cm, endpoint_loc.y_cm, nav_x, nav_y
                )
                if d < best_dist:
                    best_dist = d
                    best_nav  = nav_label

            if best_nav is not None:
                G.add_edge(
                    endpoint_loc.original_location,
                    best_nav,
                    weight=best_dist,
                    edge_type="corridor_entry",
                )

    # ── Step 5: connect corridor waypoints sequentially ────
    # Group waypoints by corridor prefix (LC, CC, RC)
    corridor_groups: dict[str, list[str]] = defaultdict(list)
    for label in waypoints:
        prefix = label.split("-")[0]     # "LC", "CC", "RC"
        corridor_groups[prefix].append(label)

    for prefix, labels in corridor_groups.items():
        # Sort by y coordinate
        labels.sort(key=lambda l: waypoints[l][1])
        for i in range(len(labels) - 1):
            a, b = labels[i], labels[i + 1]
            ax, ay = waypoints[a]
            bx, by = waypoints[b]
            dist = _euclidean(ax, ay, bx, by)
            G.add_edge(a, b, weight=dist, edge_type="corridor")

    n_nodes = G.number_of_nodes()
    n_edges = G.number_of_edges()
    logger.info(
        f"Warehouse graph built: {n_nodes} nodes, {n_edges} edges"
    )
    return G


def travel_time_s(
    G: nx.Graph,
    source: str,
    target: str,
    speed_cm_s: float = WALK_SPEED_CM_S,
) -> float:
    """
    Shortest-path travel time in seconds between two node IDs.
    Returns float('inf') if no path exists.
    """
    try:
        dist_cm = nx.shortest_path_length(
            G, source, target, weight="weight"
        )
        return dist_cm / speed_cm_s
    except (nx.NetworkXNoPath, nx.NodeNotFound):
        return float("inf")


def shortest_path_distance_cm(
    G: nx.Graph,
    source: str,
    target: str,
) -> float:
    """Shortest-path distance in centimetres."""
    try:
        return nx.shortest_path_length(G, source, target, weight="weight")
    except (nx.NetworkXNoPath, nx.NodeNotFound):
        return float("inf")
