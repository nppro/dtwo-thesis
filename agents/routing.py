"""
DTWO Picker Routing — S-shape Baseline + Largest-Gap + Congestion-Aware (S12)
===============================================================================
Five public symbols:

  s_shape_route          — S-shape heuristic baseline (unchanged)
  largest_gap_route      — Largest-gap heuristic: skip the widest gap per aisle
  inflate_graph_weights  — Calibrated cost-benefit edge inflation (S12 refactor)
  compute_live_block_probs — Live GBT prediction using current SimPy state (S12)
  plan_route_to          — Split-graph routing: decide on inflated, measure on base (S12)

Input:  list of PickLocation objects for one batch
Output: ordered list of original_location strings (the pick route)

The route starts and ends at the depot (entry/exit point = nearest
Left Corridor waypoint at y≈-29, i.e. LC-01 at approximately (66, -29)).
Depot handling (travel to/from) is managed by the SimPy picker process.

Design constraints (S12):
- s_shape_route, PickLocation, DEPOT must not be modified.
- inflate_graph_weights must not modify G in-place; uses G.copy().
- inflate_graph_weights only inflates edges with edge_type="aisle";
  "corridor" and "corridor_entry" edges are unchanged.
- compute_live_block_probs is called once per pick inside picker_process;
  it updates only the three dynamic features (time, occupancy, active_radius).
- plan_route_to routes on G_routing, measures distance on G_base — these
  two graphs MUST NOT be the same object when congestion-aware routing is active.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import networkx as nx
    import simpy
    from agents.predictor import CongestionPredictor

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


# ── Congestion-aware edge-weight inflation (S12 refactor) ─────────────────────

_WALK_SPEED_CM_S: float = 120.0   # must match simulation/warehouse_graph.py constant


def inflate_graph_weights(
    G: "nx.Graph",
    aisle_block_probs: dict[str, float],
    estimated_wait_time_s: float = 3.0,
    walk_speed_cm_s: float = _WALK_SPEED_CM_S,
) -> "nx.Graph":
    """
    Return a copy of G with physically calibrated congestion penalties on aisle edges.

    Formula (applied per aisle edge)
    ---------------------------------
        new_weight = base_distance_cm
                     + blocking_probability
                       × estimated_wait_time_s
                       × walk_speed_cm_s

    Physical calibration
    --------------------
    The penalty equals the physical distance a picker would walk during the
    expected blocking delay, converting wait time into an equivalent cm cost.
    A detour is only preferred when its extra route distance is LESS than this
    equivalent distance — ensuring re-routing is strictly cost-effective.

    Example (defaults: estimated_wait_time_s=3.0, walk_speed_cm_s=120.0):
        p=0.80 aisle → penalty = 0.80 × 3.0 × 120 =  288 cm
        p=0.40 aisle → penalty = 0.40 × 3.0 × 120 =  144 cm
        p=1.00 aisle → penalty = 1.00 × 3.0 × 120 =  360 cm (max)

    Physical rationale for estimated_wait_time_s = 3.0
    ---------------------------------------------------
    If the target aisle is occupied, the picker waits for the remaining pick
    time of the current occupant.  Assuming arrival at a random point during
    the occupant's pick, the expected residual wait is BASE_PICK_TIME_S / 2
    ≈ 6.0 / 2 = 3.0 s.  Increase this hyperparameter when empirical blocking
    durations are observed to be longer.

    Design
    ------
    - CONTINUOUS: every aisle edge receives a penalty proportional to its
      GBT blocking probability — no binary threshold.
    - ADDITIVE: penalty adds to base physical distance so corridor detours
      compete on equal footing with predicted aisle delay.
    - SimPy safety: always operates on G.copy() — the shared base graph G is
      never mutated.  Called per-pick inside picker_process; no locks needed
      (SimPy is single-threaded).
    - Condition separation: for the sequential condition the caller passes G
      directly (no inflation call) rather than relying on a gate flag.

    Parameters
    ----------
    G                     : nx.Graph — base warehouse graph (never modified)
    aisle_block_probs     : dict[aisle_label, float] — GBT blocking probs ∈ [0, 1]
    estimated_wait_time_s : float — expected blocking delay in seconds (tunable).
                            Physical default: BASE_PICK_TIME_S / 2 = 3.0 s.
    walk_speed_cm_s       : float — picker walking speed in cm/s (default: 120.0).

    Returns
    -------
    nx.Graph — copy of G with inflated aisle-edge weights.  G is unchanged.
    """
    import logging as _logging

    _log = _logging.getLogger("dtwo.agents.routing")

    if not aisle_block_probs:
        return G.copy()

    G_inflated: "nx.Graph" = G.copy()
    n_inflated: int = 0
    total_penalty_cm: float = 0.0

    for u, v, edge_data in G_inflated.edges(data=True):
        # Only penalise aisle segments; leave corridor / corridor_entry unchanged
        if edge_data.get("edge_type") != "aisle":
            continue

        aisle_label: str = str(u).rsplit("-", 1)[0]
        prob: float = aisle_block_probs.get(aisle_label, 0.0)

        if prob <= 0.0:
            continue

        base_weight: float = float(edge_data.get("weight", 1.0))
        # Cost-benefit: take detour only when detour < expected waiting distance
        penalty: float = prob * estimated_wait_time_s * walk_speed_cm_s
        G_inflated[u][v]["weight"] = base_weight + penalty
        n_inflated += 1
        total_penalty_cm += penalty

    _log.debug(
        "inflate_graph_weights: %d aisle edges inflated | "
        "estimated_wait_time_s=%.1f | walk_speed_cm_s=%.1f | "
        "mean_penalty=%.2f cm",
        n_inflated,
        estimated_wait_time_s,
        walk_speed_cm_s,
        total_penalty_cm / max(n_inflated, 1),
    )

    return G_inflated


# ── Live blocking-probability computation (S12) ───────────────────────────────

def compute_live_block_probs(
    current_time_s: float,
    aisle_resources: "dict[str, simpy.Resource]",
    static_feature_dicts: dict[str, dict[str, float]],
    predictor: "CongestionPredictor",
    aisle_geometry: "dict[str, tuple[float, float]] | None" = None,
) -> dict[str, float]:
    """
    Compute per-aisle blocking probabilities at the current simulation moment.

    Called inside the SimPy ``picker_process`` coroutine at each routing
    decision point, using the live simulation clock (``env.now``) and the
    current aisle-resource occupancy levels.

    Three of the seven GBT features are refreshed with live values:

    ========================  ==============================================
    Feature                   Live value
    ========================  ==============================================
    time_since_release_s      current_time_s  (= float(env.now))
    occupancy                 len(res.users) + len(res.queue) for this aisle
    active_pickers_radius     Σ occupancies of other aisles B where
                              |x_mid_B − x_mid_A| < 2 × aisle_width_A
                              (matches feature_engineering.py definition;
                              falls back to global sum if aisle_geometry
                              is not provided)
    ========================  ==============================================

    The remaining four static features (wave_size, sku_density,
    cross_aisle_proximity, historical_blocking_rate) are unchanged from the
    pre-computed snapshot.

    Variance mechanism
    ------------------
    With ``random.seed`` set per-replication in ``replication_runner.py``,
    stochastic pick times cause different aisle occupancy patterns at each
    ``env.now`` across replications.  This naturally produces different
    ``live_probs`` values → different routing decisions → non-zero variance
    in travel distance across replications.

    Parameters
    ----------
    current_time_s        : float
        Simulation clock at the routing decision point (``float(env.now)``).
    aisle_resources       : dict[aisle_label, simpy.Resource]
        Live SimPy resources — one per aisle label, from ``run_wave_simulation``.
    static_feature_dicts  : dict[aisle_label, dict[str, float]]
        Pre-computed from ``AisleFeatures.to_dict()`` at wave start.
        Must contain all seven EXPECTED_FEATURES keys.
    predictor             : CongestionPredictor
        Loaded GBT predictor exposing
        ``predict_proba(aisle_features: dict[str, float]) -> float``.
    aisle_geometry        : dict[aisle_label, (x_mid, aisle_width)] | None
        Per-aisle spatial geometry used to compute ``active_pickers_radius``
        with the same spatial filter as ``feature_engineering.py``:
        counts pickers in other aisles whose x-midpoint is within
        2 × this aisle's width.  Built from aisle_segments.x_start_cm /
        x_end_cm in the experiment scripts and threaded through
        ``run_wave_simulation`` → ``compute_live_block_probs``.
        When ``None``, falls back to the global occupancy sum (backward-
        compatible but semantically mismatched with the training feature).

    Returns
    -------
    dict[aisle_label, float]
        Blocking probability ∈ [0, 1] per aisle label.
    """
    # Build a single occupancy snapshot to avoid repeated len() calls
    aisle_occupancy: dict[str, int] = {
        label: len(res.users) + len(res.queue)
        for label, res in aisle_resources.items()
    }

    result: dict[str, float] = {}
    for aisle_label, base_feat in static_feature_dicts.items():
        occ: int = aisle_occupancy.get(aisle_label, 0)

        # active_pickers_radius: match the training-time definition from
        # feature_engineering._compute_active_pickers_radius — count pickers
        # in other aisles whose x-midpoint is within 2 × this aisle's width.
        if aisle_geometry is not None and aisle_label in aisle_geometry:
            x_mid_a, w_a = aisle_geometry[aisle_label]
            radius_count: int = 0
            for other_label, other_occ in aisle_occupancy.items():
                # Skip the current aisle and empty aisles early to avoid
                # geometry lookup overhead in large warehouses.
                if other_label == aisle_label or other_occ == 0:
                    continue
                other_geom = aisle_geometry.get(other_label)
                if other_geom is None:
                    continue
                x_mid_b, _ = other_geom
                if abs(x_mid_b - x_mid_a) < 2.0 * w_a:
                    radius_count += other_occ
            active_radius: int = radius_count
        else:
            # Fallback: global sum of ALL aisles (including the target aisle
            # itself), matching the original implementation exactly.
            # Note: the training feature excludes the target row via
            # np.fill_diagonal, so this path is semantically mismatched —
            # use only when aisle_geometry is unavailable.
            active_radius = sum(aisle_occupancy.values())

        # Shallow copy — all values are float primitives, so this is safe
        live_feat: dict[str, float] = dict(base_feat)
        live_feat["time_since_release_s"]  = float(current_time_s)
        live_feat["occupancy"]             = float(occ)
        live_feat["active_pickers_radius"] = float(active_radius)

        result[aisle_label] = predictor.predict_proba(live_feat)

    return result


# ── Split-graph routing: route on inflated, measure on base (S12) ─────────────

def plan_route_to(
    G_base: "nx.Graph",
    G_routing: "nx.Graph",
    source: str,
    target: str,
) -> tuple[float, float]:
    """
    Compute travel cost using split-graph routing.

    Finds the shortest path using **G_routing** (congestion-inflated so the
    routing DECISION avoids hot aisles), then measures the ACTUAL physical
    distance along that path on **G_base** (so that logged
    ``travel_distance_cm`` is not contaminated by penalty inflation).

    This separation eliminates the travel-distance explosion observed when
    inflated-edge weights were used for both routing and measurement:
    previously ``travel_cm = travel_secs_on_inflated_graph × WALK_SPEED``
    logged phantom distances that included the congestion penalty.

    Parameters
    ----------
    G_base    : nx.Graph
        Base warehouse graph with physical edge weights in cm.
    G_routing : nx.Graph
        Congestion-inflated copy from ``inflate_graph_weights()``, or the
        same object as G_base for s_shape / largest_gap strategies.
    source    : str — source node label (current picker position)
    target    : str — destination node label (next pick location)

    Returns
    -------
    (actual_distance_cm, actual_travel_time_s)
        actual_distance_cm   : physical path length on G_base — logged metric.
        actual_travel_time_s : actual_distance_cm / _WALK_SPEED_CM_S — SimPy
                               timeout duration.

    Falls back to a Euclidean straight-line estimate on G_base node coordinates
    if no graph path exists between source and target.
    """
    import math
    import networkx as nx

    try:
        path: list[str] = nx.shortest_path(
            G_routing, source, target, weight="weight"
        )
    except (nx.NetworkXNoPath, nx.NodeNotFound):
        src_data = G_base.nodes.get(source, {})
        tgt_data = G_base.nodes.get(target, {})
        dist_cm: float = 0.0
        if src_data and tgt_data:
            dist_cm = math.sqrt(
                (tgt_data.get("x", 0.0) - src_data.get("x", 0.0)) ** 2
                + (tgt_data.get("y", 0.0) - src_data.get("y", 0.0)) ** 2
            )
        return dist_cm, dist_cm / _WALK_SPEED_CM_S

    # Measure actual physical distance on the BASE graph (no inflation)
    actual_dist_cm: float = sum(
        G_base[u][v].get("weight", 0.0)
        for u, v in zip(path[:-1], path[1:])
    )
    return actual_dist_cm, actual_dist_cm / _WALK_SPEED_CM_S
