"""
DTWO Picker Routing — S-shape Baseline + Largest-Gap + Congestion-Aware (S09)
===============================================================================
Three picker routing strategies:

  s_shape_route        — S-shape heuristic baseline (unchanged from S07)
  largest_gap_route    — Largest-gap heuristic: skip the widest gap per aisle
  inflate_graph_weights— Congestion-aware edge inflation for GBT-flagged aisles

Input:  list of PickLocation objects for one batch
Output: ordered list of original_location strings (the pick route)

The route starts and ends at the depot (entry/exit point = nearest
Left Corridor waypoint at y≈-29, i.e. LC-01 at approximately (66, -29)).
Depot handling (travel to/from) is managed by the SimPy picker process.

Design constraints (S09):
- s_shape_route, PickLocation, DEPOT must not be modified.
- inflate_graph_weights must not modify G in-place; uses G.copy().
- inflate_graph_weights only inflates edges with edge_type="aisle";
  "corridor" and "corridor_entry" edges are unchanged.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import networkx as nx

DEPOT = "LC-01"   # entry/exit point — leftmost corridor, bottom of warehouse


@dataclass
class PickLocation:
    original_location: str
    x_cm: float
    y_cm: float
    aisle_label: str = ""

    def __post_init__(self) -> None:
        if not self.aisle_label:
            self.aisle_label = self.original_location.rsplit("-", 1)[0]


def s_shape_route(
    pick_locations: list[PickLocation],
) -> list[str]:
    """
    Compute an S-shape pick route.

    Returns ordered list of original_location strings,
    not including the depot start/end (handled by SimPy process).

    Algorithm:
    1. Group pick locations by aisle_label
    2. Sort aisles by representative x_cm (mean, ascending)
    3. Even-indexed aisles (0, 2, …): visit bottom-to-top (ascending y_cm)
       Odd-indexed aisles  (1, 3, …): visit top-to-bottom (descending y_cm)
    4. Concatenate all ordered picks into one route list
    """
    if not pick_locations:
        return []

    # Group by aisle
    aisle_map: dict[str, list[PickLocation]] = {}
    for pl in pick_locations:
        aisle_map.setdefault(pl.aisle_label, []).append(pl)

    # Sort aisles by mean x_cm (ascending)
    sorted_aisles = sorted(
        aisle_map.items(),
        key=lambda kv: sum(p.x_cm for p in kv[1]) / len(kv[1]),
    )

    route: list[str] = []
    for idx, (aisle_label, aisle_locs) in enumerate(sorted_aisles):
        # Alternate direction: even → ascending y, odd → descending y
        reverse = (idx % 2 == 1)
        ordered = sorted(aisle_locs, key=lambda p: p.y_cm, reverse=reverse)
        route.extend(p.original_location for p in ordered)

    return route


# ── Largest-gap routing heuristic (S09) ───────────────────────────────────────

def largest_gap_route(
    pick_locations: list[PickLocation],
) -> list[str]:
    """
    Largest-gap picker routing heuristic.

    For each aisle (sorted by mean x_cm ascending), identify the largest
    gap between consecutive pick y-positions.  Enter from the depot-side
    end (bottom, ascending y), traverse picks below the gap, skip to top
    of aisle and traverse picks above the gap in reverse — exiting through
    the gap rather than traversing the full aisle.  If no gap exists (single
    pick, or all picks span the full aisle with no distinct gap), default to
    full S-shape traversal for that aisle.

    Returns ordered list of original_location strings (no depot endpoints).

    Algorithm per aisle
    -------------------
    1. Sort picks by y_cm ascending.
    2. Compute gaps between consecutive pick y-positions.
    3. If only one pick (no gap): emit the single pick.
    4. Find the largest gap.  If all gaps are equal (or there is no gap),
       fall back to S-shape bottom→top traversal for this aisle.
    5. Split picks into below-gap group (y ≤ gap_start) and above-gap group
       (y > gap_end).
    6. Emit below-gap picks bottom→top, then above-gap picks top→bottom.
       This avoids traversing the empty gap region and exits via the gap side.
    """
    if not pick_locations:
        return []

    # Group by aisle
    aisle_map: dict[str, list[PickLocation]] = {}
    for pl in pick_locations:
        aisle_map.setdefault(pl.aisle_label, []).append(pl)

    # Sort aisles by mean x_cm (ascending) — same ordering as s_shape_route
    sorted_aisles = sorted(
        aisle_map.items(),
        key=lambda kv: sum(p.x_cm for p in kv[1]) / len(kv[1]),
    )

    route: list[str] = []

    for _aisle_label, aisle_locs in sorted_aisles:
        # Sort picks by y_cm ascending (bottom → top)
        sorted_locs = sorted(aisle_locs, key=lambda p: p.y_cm)

        if len(sorted_locs) == 1:
            # Single pick — no gap decision needed
            route.append(sorted_locs[0].original_location)
            continue

        # Compute gaps between consecutive picks
        gaps: list[tuple[float, int]] = []   # (gap_size, index_of_lower_pick)
        for i in range(len(sorted_locs) - 1):
            gap_size = sorted_locs[i + 1].y_cm - sorted_locs[i].y_cm
            gaps.append((gap_size, i))

        # Find the index of the largest gap
        max_gap_size, max_gap_idx = max(gaps, key=lambda g: g[0])

        # If the maximum gap size is 0 or all gaps are equal,
        # fall back to S-shape (bottom → top) for this aisle
        all_equal = all(g[0] == max_gap_size for g in gaps)
        if max_gap_size <= 0 or (all_equal and len(gaps) > 1):
            # Fallback: full traversal bottom→top
            route.extend(p.original_location for p in sorted_locs)
            continue

        # Split: below-gap (indices 0 .. max_gap_idx inclusive)
        #        above-gap (indices max_gap_idx+1 .. end)
        below_gap = sorted_locs[: max_gap_idx + 1]   # ascending y order
        above_gap = sorted_locs[max_gap_idx + 1 :]   # ascending y — emit reversed

        # Emit below-gap picks bottom→top (ascending y)
        route.extend(p.original_location for p in below_gap)
        # Emit above-gap picks top→bottom (descending y)
        route.extend(p.original_location for p in reversed(above_gap))

    return route


# ── Congestion-aware edge-weight inflation (S09) ───────────────────────────────

def inflate_graph_weights(
    G: "nx.Graph",
    aisle_block_probs: dict[str, float],   # aisle_label → GBT blocking probability
    inflation_factor: float = 3.0,          # edge weight multiplier for flagged aisles
    threshold: float = 0.5,                 # probability above which aisle is "flagged"
) -> "nx.Graph":
    """
    Return a copy of G with edge weights inflated for high-congestion aisles.

    For each edge whose 'aisle_label' attribute matches a flagged aisle
    (predict_proba ≥ threshold), multiply its 'weight' by inflation_factor.
    Edges without an 'aisle_label' attribute (corridor edges) are unchanged.

    The inflated graph is used by run_wave_simulation() to steer pickers
    away from congested aisles when alternative paths exist via corridors.

    Design constraints (S09):
    - Returns a NEW graph (G is never modified in-place); uses G.copy().
    - inflation_factor ∈ [1.0, 5.0] per tech-stack.md hyperparameter grid.
    - threshold = 0.5 default (binary: flagged / not flagged).
    - Only edges with edge_type == "aisle" are inflated; "corridor" and
      "corridor_entry" edges are unchanged.

    Aisle-label derivation for storage-location edges:
      original_location.rsplit("-", 1)[0]   → aisle_label
    An edge is inflated if BOTH its endpoints share the same aisle_label
    AND that aisle's predicted probability ≥ threshold.
    This is equivalent to checking edge_type == "aisle" AND the derived label.

    Parameters
    ----------
    G                : nx.Graph — original warehouse layout graph (not modified)
    aisle_block_probs: dict mapping aisle_label → blocking probability in [0,1]
    inflation_factor : float — weight multiplier; valid range [1.0, 5.0]
    threshold        : float — minimum probability to flag an aisle

    Returns
    -------
    nx.Graph — deep copy of G with inflated edge weights for flagged aisles.
               The original G is unchanged.
    """
    import networkx as nx

    # Build the set of flagged aisle labels up-front for O(1) lookup
    flagged_aisles: set[str] = {
        aisle for aisle, prob in aisle_block_probs.items()
        if prob >= threshold
    }

    # Work on a copy — never mutate the shared original graph
    G_inflated: "nx.Graph" = G.copy()

    for u, v, edge_data in G_inflated.edges(data=True):
        # Only inflate "aisle" typed edges
        if edge_data.get("edge_type") != "aisle":
            continue

        # Derive aisle_label from either endpoint (both share the same label
        # for aisle edges by the warehouse_graph.py construction convention)
        aisle_label = str(u).rsplit("-", 1)[0]

        if aisle_label in flagged_aisles:
            current_weight = edge_data.get("weight", 1.0)
            G_inflated[u][v]["weight"] = current_weight * inflation_factor

    return G_inflated
