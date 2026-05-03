"""
DTWO Synthetic Warehouse Layout Generator
==========================================
Generates synthetic warehouse graphs and picking waves for RQ3 layout
topology sensitivity experiments.

Key design:
  - Pure Python, zero DB dependency — graphs built entirely from parameters.
  - Compatible with run_wave_simulation(): same node/edge attribute schema
    as build_graph() in warehouse_graph.py.
  - DEPOT node is "LC-01" (leftmost corridor, bottom) — matches routing.py DEPOT.
  - Location labels: "A{i:02d}-{j:02d}" → aisle_label = "A{i:02d}" (rsplit-safe).
  - Nav waypoints: "LC-{m:02d}" (corridor 0), "CC-{m:02d}" (corridor 1),
    "RC-{m:02d}" (corridor 2), "XC-{m:02d}" (corridor 3), etc.

Graph node attributes (matching warehouse_graph.py):
  node_type : "loc" | "nav"
  x         : float  (centimetres, x-axis)
  y         : float  (centimetres, y-axis)
  z         : float  (always 1.0 for 2D synthetic layouts)

Graph edge attributes:
  weight    : float  (Euclidean distance in centimetres)
  edge_type : "aisle" | "corridor" | "corridor_entry"
"""
from __future__ import annotations

import math
import random as _random
from dataclasses import dataclass, field
from typing import NamedTuple

import networkx as nx

# Import WALK_SPEED_CM_S from warehouse_graph to avoid redefining the constant.
from simulation.warehouse_graph import WALK_SPEED_CM_S  # noqa: F401 (re-exported)

# Import TROLLEY_CAPACITY and DEPOT for reference; do not redefine them.
from agents.batching import TROLLEY_CAPACITY           # noqa: F401
from agents.routing import DEPOT                       # = "LC-01"

# ── Corridor naming ────────────────────────────────────────────────────────────
# Corridor prefixes mirror the real footwear warehouse (LC, CC, RC).
# Additional corridors beyond 3 use XC, YC, ZC, etc.
_CORRIDOR_PREFIXES = ["LC", "CC", "RC", "XC", "YC", "ZC", "WC", "VC"]


def _corridor_prefix(k: int) -> str:
    """Return the corridor label prefix for corridor index k."""
    if k < len(_CORRIDOR_PREFIXES):
        return _CORRIDOR_PREFIXES[k]
    return f"C{k:02d}"


def _nav_label(k: int, m: int) -> str:
    """
    Nav waypoint label for corridor k, position index m (1-indexed).
    Example: k=0, m=1 → "LC-01" = DEPOT
    """
    return f"{_corridor_prefix(k)}-{m:02d}"


def _loc_label(i: int, j: int) -> str:
    """
    Storage location label for aisle i, position j (both 0-indexed).
    rsplit('-', 1)[0] → aisle_label = f"A{i:02d}"
    """
    return f"A{i:02d}-{j:02d}"


def _aisle_label(i: int) -> str:
    """Aisle label for aisle index i."""
    return f"A{i:02d}"


def _euclidean(x1: float, y1: float, x2: float, y2: float) -> float:
    return math.sqrt((x2 - x1) ** 2 + (y2 - y1) ** 2)


# ─────────────────────────────────────────────────────────────────────────────
# LayoutConfig
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class LayoutConfig:
    """
    Parameters defining one synthetic warehouse layout.

    Attributes
    ----------
    n_aisles : int
        Total parallel aisles (6, 12, 18, 24).
    n_cross_aisles : int
        Number of horizontal cross-aisle connections (0, 1, 2, 3, 4).
    n_corridors : int
        Number of vertical corridor spines (2, 3, 4).
    locs_per_aisle : int
        Storage locations per aisle (fixed at 10 for comparability).
    aisle_spacing_cm : float
        x-distance between adjacent parallel aisles (cm).
    aisle_length_cm : float
        y-span of each aisle (cm) — matches footwear dataset at 1440 cm.
    corridor_spacing_cm : float
        x-distance between adjacent corridor spines (cm).
    """
    n_aisles:          int
    n_cross_aisles:    int
    n_corridors:       int
    locs_per_aisle:    int   = 10
    aisle_spacing_cm:  float = 180.0
    aisle_length_cm:   float = 1440.0
    corridor_spacing_cm: float = 300.0    # used only for reference; corridor x computed from span

    def __post_init__(self) -> None:
        if self.n_aisles < 1:
            raise ValueError(f"n_aisles must be >= 1, got {self.n_aisles}")
        if self.n_corridors < 1:
            raise ValueError(f"n_corridors must be >= 1, got {self.n_corridors}")
        if self.locs_per_aisle < 2:
            raise ValueError(f"locs_per_aisle must be >= 2, got {self.locs_per_aisle}")
        if self.n_cross_aisles < 0:
            raise ValueError(f"n_cross_aisles must be >= 0, got {self.n_cross_aisles}")


# ─────────────────────────────────────────────────────────────────────────────
# Public helpers
# ─────────────────────────────────────────────────────────────────────────────

def get_all_loc_labels(config: LayoutConfig) -> list[str]:
    """
    Return every storage location label for this layout config.

    Labels are of the form "A{i:02d}-{j:02d}" where:
      i ∈ [0, n_aisles)
      j ∈ [0, locs_per_aisle)

    Order: aisle-major, position-minor (i fast, j fast).
    """
    return [
        _loc_label(i, j)
        for i in range(config.n_aisles)
        for j in range(config.locs_per_aisle)
    ]


def make_synthetic_aisle_segment_map(config: LayoutConfig) -> dict[str, int]:
    """
    Return {aisle_label: dummy_int_id} for all aisles in this config.

    Dummy IDs start at 1 and are consecutive — they are used only as
    SimPy Resource keys in run_wave_simulation(); they are not FK-verified
    against the DB for synthetic runs.
    """
    return {
        _aisle_label(i): i + 1
        for i in range(config.n_aisles)
    }


# ─────────────────────────────────────────────────────────────────────────────
# build_synthetic_graph
# ─────────────────────────────────────────────────────────────────────────────

def build_synthetic_graph(config: LayoutConfig) -> nx.Graph:
    """
    Build a synthetic warehouse layout graph compatible with run_wave_simulation().

    Algorithm
    ---------
    1. Place n_aisles parallel aisles spaced aisle_spacing_cm apart in x.
       Add locs_per_aisle storage-location ("loc") nodes per aisle, evenly along y.
       Connect consecutive locs within each aisle: edge_type="aisle".

    2. Place n_corridors vertical corridor spines.
       Evenly distribute corridor x-positions across the warehouse x-span.
       Add nav waypoints every ~100 cm along y for each corridor: node_type="nav".
       Connect consecutive corridor waypoints: edge_type="corridor".

    3. Connect each aisle's bottom and top location to the nearest corridor nav
       waypoint by Euclidean distance: edge_type="corridor_entry".

    4. Add n_cross_aisles horizontal cross-connections between adjacent aisles.
       Distribute evenly across the aisle y-span.
       Cross-aisle edges connect adjacent "loc" nodes at the same y-level:
       edge_type="aisle" (same type — cross-aisles widen traversal options).

    Node attribute schema (matches warehouse_graph.py):
        node_type : "loc" | "nav"
        x         : float (cm)
        y         : float (cm)
        z         : float (always 1.0)

    Edge attribute schema:
        weight    : float (Euclidean distance in cm)
        edge_type : "aisle" | "corridor" | "corridor_entry"

    Returns
    -------
    nx.Graph with DEPOT node "LC-01" guaranteed to exist.
    """
    START_X = 100.0          # x-position of first (leftmost) aisle
    NAV_STEP_CM = 100.0      # spacing between nav waypoints along y

    G = nx.Graph()

    # ── Step 1: Aisle storage location nodes ──────────────────────────────────
    # Aisle i is at x = START_X + i * aisle_spacing_cm
    # Location j in aisle i is at y = j * (aisle_length_cm / (locs_per_aisle - 1))
    # so locations span exactly [0, aisle_length_cm].

    aisle_x: list[float] = [
        START_X + i * config.aisle_spacing_cm
        for i in range(config.n_aisles)
    ]

    # y positions: evenly spaced from 0 to aisle_length_cm
    loc_y_positions = [
        j * config.aisle_length_cm / (config.locs_per_aisle - 1)
        for j in range(config.locs_per_aisle)
    ]

    # Add loc nodes and within-aisle edges
    for i in range(config.n_aisles):
        x = aisle_x[i]
        for j in range(config.locs_per_aisle):
            label = _loc_label(i, j)
            y = loc_y_positions[j]
            G.add_node(label, node_type="loc", x=x, y=y, z=1.0)

        # Connect consecutive locations in this aisle
        for j in range(config.locs_per_aisle - 1):
            u = _loc_label(i, j)
            v = _loc_label(i, j + 1)
            y_u = loc_y_positions[j]
            y_v = loc_y_positions[j + 1]
            dist = abs(y_v - y_u)    # aisles are vertical → x identical, only y differs
            G.add_edge(u, v, weight=dist, edge_type="aisle")

    # ── Step 2: Corridor spine nav waypoint nodes ──────────────────────────────
    # Corridors span the full warehouse x-range including some margin.
    # x-span: from 0 to START_X + (n_aisles-1)*aisle_spacing_cm + START_X
    #       = 2*START_X + (n_aisles-1)*aisle_spacing_cm  (symmetric margin)
    # For n_corridors==1: place at centre of x-span.
    # For n_corridors>1: corridors at x = 0 and x = total_x_span, plus intermediates.

    total_x_span = 2 * START_X + (config.n_aisles - 1) * config.aisle_spacing_cm

    if config.n_corridors == 1:
        corridor_x_positions: list[float] = [total_x_span / 2.0]
    else:
        corridor_x_positions = [
            k * total_x_span / (config.n_corridors - 1)
            for k in range(config.n_corridors)
        ]

    # Nav waypoints every NAV_STEP_CM from y=0 to y=aisle_length_cm.
    # Ensure the exact endpoint at y=aisle_length_cm is included even when
    # aisle_length_cm is not an exact multiple of NAV_STEP_CM.
    # m is 1-indexed so that the bottom waypoint is m=1 ("LC-01" = DEPOT).
    nav_y_positions: list[float] = [
        m * NAV_STEP_CM
        for m in range(int(config.aisle_length_cm / NAV_STEP_CM) + 1)
    ]
    if nav_y_positions[-1] != config.aisle_length_cm:
        nav_y_positions.append(config.aisle_length_cm)
    n_nav_per_corridor = len(nav_y_positions)

    # {nav_label: (x, y)} — needed later for corridor-entry connection
    nav_coords: dict[str, tuple[float, float]] = {}

    for k in range(config.n_corridors):
        cx = corridor_x_positions[k]
        for m_idx, nav_y in enumerate(nav_y_positions):
            m = m_idx + 1   # 1-indexed → first waypoint is m=1, label "LC-01"
            label = _nav_label(k, m)
            G.add_node(label, node_type="nav", x=cx, y=nav_y, z=1.0)
            nav_coords[label] = (cx, nav_y)

        # Connect consecutive corridor waypoints (along y-axis)
        for m_idx in range(n_nav_per_corridor - 1):
            u = _nav_label(k, m_idx + 1)
            v = _nav_label(k, m_idx + 2)
            y_u = nav_y_positions[m_idx]
            y_v = nav_y_positions[m_idx + 1]
            dist = abs(y_v - y_u)
            G.add_edge(u, v, weight=dist, edge_type="corridor")

    # Guarantee DEPOT ("LC-01") exists as a node.
    # Since corridor k=0 uses "LC" prefix and m=1 → "LC-01" is always the
    # first nav waypoint of the leftmost corridor (y=0). Verify here:
    if DEPOT not in G.nodes:
        # Fallback: add DEPOT at leftmost corridor, y=0
        G.add_node(DEPOT, node_type="nav", x=corridor_x_positions[0], y=0.0, z=1.0)
        nav_coords[DEPOT] = (corridor_x_positions[0], 0.0)

    # ── Step 3: Connect aisle endpoints to nearest corridor nav waypoint ───────
    # For each aisle: connect bottom loc (j=0) and top loc (j=locs_per_aisle-1)
    # to their nearest nav waypoint by Euclidean distance.

    all_nav_labels = list(nav_coords.keys())

    for i in range(config.n_aisles):
        bottom_label = _loc_label(i, 0)
        top_label    = _loc_label(i, config.locs_per_aisle - 1)

        for loc_label in [bottom_label, top_label]:
            loc_x = G.nodes[loc_label]["x"]
            loc_y = G.nodes[loc_label]["y"]

            best_nav  = None
            best_dist = float("inf")
            for nav_lbl in all_nav_labels:
                nav_x, nav_y = nav_coords[nav_lbl]
                d = _euclidean(loc_x, loc_y, nav_x, nav_y)
                if d < best_dist:
                    best_dist = d
                    best_nav  = nav_lbl

            if best_nav is not None:
                G.add_edge(loc_label, best_nav,
                           weight=best_dist, edge_type="corridor_entry")

    # ── Step 4: Cross-aisle horizontal connections ─────────────────────────────
    # Place n_cross_aisles horizontal connections between adjacent aisles.
    # y-positions are evenly distributed across [0, aisle_length_cm], excluding
    # exact 0 and aisle_length_cm (those are already connected via corridors).
    # Each cross-aisle connects the nearest loc node in each adjacent pair of
    # aisles at the target y-level.

    if config.n_cross_aisles > 0 and config.n_aisles >= 2:
        # Determine cross-aisle y-positions
        # Distribute n_cross_aisles points evenly in (0, aisle_length_cm)
        cross_y_positions: list[float] = [
            (ca + 1) * config.aisle_length_cm / (config.n_cross_aisles + 1)
            for ca in range(config.n_cross_aisles)
        ]

        for ca_y in cross_y_positions:
            # For each adjacent aisle pair (i, i+1):
            for i in range(config.n_aisles - 1):
                # Find the loc in aisle i and aisle i+1 closest to ca_y
                def _nearest_loc(aisle_idx: int, target_y: float) -> tuple[str, float]:
                    best_label = _loc_label(aisle_idx, 0)
                    best_dy = abs(loc_y_positions[0] - target_y)
                    for j in range(1, config.locs_per_aisle):
                        dy = abs(loc_y_positions[j] - target_y)
                        if dy < best_dy:
                            best_dy = dy
                            best_label = _loc_label(aisle_idx, j)
                    return best_label, G.nodes[best_label]["y"]

                u_label, u_y = _nearest_loc(i, ca_y)
                v_label, v_y = _nearest_loc(i + 1, ca_y)

                # x-distance between adjacent aisles
                u_x = G.nodes[u_label]["x"]
                v_x = G.nodes[v_label]["x"]
                dist = _euclidean(u_x, u_y, v_x, v_y)

                # Don't add duplicate edges
                if not G.has_edge(u_label, v_label):
                    G.add_edge(u_label, v_label, weight=dist, edge_type="cross_aisle")

    return G


# ─────────────────────────────────────────────────────────────────────────────
# WaveAssignment proxy (no DB dependency)
# ─────────────────────────────────────────────────────────────────────────────

class _WA:
    """
    Lightweight WaveAssignment proxy for batching and simulation functions.

    Attributes match what run_wave_simulation() and form_fcfs_batches() expect:
      .id                : int — unique wave-assignment ID
      .quantity_to_pick  : int — always 1 for synthetic waves
      .original_location : str — must be a "loc" node in the layout graph
    """
    __slots__ = ("id", "quantity_to_pick", "original_location")

    def __init__(self, wa_id: int, original_location: str) -> None:
        self.id = wa_id
        self.quantity_to_pick = 1
        self.original_location = original_location


# ─────────────────────────────────────────────────────────────────────────────
# generate_synthetic_wave
# ─────────────────────────────────────────────────────────────────────────────

def generate_synthetic_wave(
    config: LayoutConfig,
    n_picks: int,
    rng: _random.Random,
    wave_id: int = 1,
) -> tuple[
    list[_WA],          # proxy WaveAssignment objects
    dict[int, str],     # pick_location_map: {wa_id: original_location}
    dict[int, int],     # operator_id_map: {wa_id: operator_id=1}
    dict[int, int],     # quantity_map: {wa_id: 1}
]:
    """
    Generate one synthetic picking wave of n_picks picks.

    Picks are sampled uniformly at random (with replacement possible, but
    corrected by sampling without replacement when n_picks <= n_total_locs).

    Parameters
    ----------
    config   : LayoutConfig describing the warehouse layout.
    n_picks  : Number of pick tasks to generate.
    rng      : random.Random instance for reproducibility (seeded by caller).
    wave_id  : Synthetic wave ID (not used for DB lookup; embedded in wa_ids).

    Returns
    -------
    was              : list of _WA proxy objects (have .id, .quantity_to_pick,
                       .original_location attributes).
    pick_location_map: {wa_id: original_location}  — passed to run_wave_simulation.
    operator_id_map  : {wa_id: 1}  — single synthetic operator for all picks.
    quantity_map     : {wa_id: 1}  — all picks have quantity 1.
    """
    all_locs = get_all_loc_labels(config)
    n_total  = len(all_locs)

    if n_picks <= n_total:
        chosen_locs = rng.sample(all_locs, n_picks)
    else:
        # More picks than locations: sample with replacement
        chosen_locs = [rng.choice(all_locs) for _ in range(n_picks)]

    # Generate unique WA IDs: embed wave_id to avoid collisions across waves
    base_id = wave_id * 100_000

    was: list[_WA] = []
    pick_location_map: dict[int, str] = {}
    operator_id_map:   dict[int, int] = {}
    quantity_map:      dict[int, int] = {}

    for k, loc in enumerate(chosen_locs):
        wa_id = base_id + k
        wa = _WA(wa_id=wa_id, original_location=loc)
        was.append(wa)
        pick_location_map[wa_id] = loc
        operator_id_map[wa_id]   = 1   # single synthetic operator
        quantity_map[wa_id]      = 1

    return was, pick_location_map, operator_id_map, quantity_map
