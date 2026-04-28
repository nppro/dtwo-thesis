"""
DTWO Order Batching — FCFS Baseline + Congestion-Aware Strategies
==================================================================
Four batching conditions for the RQ2 ablation study:

  (a) form_fcfs_batches           — FCFS baseline (S05)
  (b) form_static_penalty_batches — seed-based, static congestion penalty
  (c) form_posthoc_penalty_batches— FCFS first, then swap-based refinement
  (d) form_congestion_aware_batches — seed + CW savings + GBT penalty [PRIMARY]

All four functions return list[Batch] with the same external interface.
No DB queries inside any batching function — all data is passed as arguments.

Trolley capacity: 27 items (thesis-overview.md).
One batch → one picker tour → one SimPy picker process.

Congestion penalty weight λ ∈ [0, 1]:
  λ=0.0  — pure savings / travel optimisation (no congestion awareness)
  λ=1.0  — pure congestion avoidance (ignores travel savings)
  λ=0.5  — balanced default used in comparison table
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import networkx as nx

if TYPE_CHECKING:
    from agents.congestion_predictor import CongestionPredictor
    from db.models import WaveAssignment

logger = logging.getLogger("dtwo.agents.batching")

TROLLEY_CAPACITY = 27   # items per picker tour


# ── Batch dataclass (unchanged from S05) ──────────────────────────────────────

@dataclass
class Batch:
    wave_assignment_ids: list[int] = field(default_factory=list)
    total_quantity: int = 0

    @property
    def is_full(self) -> bool:
        return self.total_quantity >= TROLLEY_CAPACITY

    def add(self, wa_id: int, quantity: int) -> None:
        self.wave_assignment_ids.append(wa_id)
        self.total_quantity += quantity


# ── Condition (a) — FCFS baseline (unchanged from S05) ────────────────────────

def form_fcfs_batches(
    wave_assignments: list["WaveAssignment"],
) -> list[Batch]:
    """
    Form FCFS batches from a list of WaveAssignment ORM objects.

    WaveAssignments are taken in list order (insertion/query order).
    Each batch fills up to TROLLEY_CAPACITY items.
    Returns list of Batch objects (one per picker tour).
    """
    batches: list[Batch] = []
    current = Batch()

    for wa in wave_assignments:
        qty = wa.quantity_to_pick

        # If current batch is full, seal it and start a new one
        if current.is_full:
            batches.append(current)
            current = Batch()

        # If adding this pick would overflow and we already have items,
        # seal current batch first
        if current.total_quantity + qty > TROLLEY_CAPACITY and current.wave_assignment_ids:
            batches.append(current)
            current = Batch()

        current.add(wa.id, qty)

    if current.wave_assignment_ids:
        batches.append(current)

    return batches


# ── Shared data structure ──────────────────────────────────────────────────────

@dataclass
class AisleFeatures:
    """
    Pre-computed per-aisle feature snapshot used by all congestion-aware strategies.

    Built once per wave at batching time via compute_aisle_features_snapshot().
    Passed to all four batching functions — no DB queries inside the functions.

    Field semantics match EXPECTED_FEATURES in agents/feature_engineering.py.
    At batching time, occupancy and active_pickers_radius are 0 because
    no pickers have departed the depot yet.
    """
    occupancy: int
    wave_size: int
    time_since_release_s: float
    active_pickers_radius: int
    sku_density: float
    cross_aisle_proximity: float
    historical_blocking_rate: float

    def to_dict(self) -> dict[str, float]:
        """
        Return a dict matching the EXPECTED_FEATURES key order required by
        CongestionPredictor.predict_proba(aisle_features: dict) -> float.
        """
        return {
            "occupancy":               float(self.occupancy),
            "wave_size":               float(self.wave_size),
            "time_since_release_s":    float(self.time_since_release_s),
            "active_pickers_radius":   float(self.active_pickers_radius),
            "sku_density":             float(self.sku_density),
            "cross_aisle_proximity":   float(self.cross_aisle_proximity),
            "historical_blocking_rate": float(self.historical_blocking_rate),
        }


# ── Private helpers ────────────────────────────────────────────────────────────

def _get_wa_location(wa: Any) -> str | None:
    """
    Extract original_location from a WaveAssignment.

    Supports both real SQLAlchemy ORM objects (wa.location.original_location)
    and lightweight test stubs (wa.original_location direct attribute).
    Returns None if neither is available.
    """
    # Test stub: original_location is a direct attribute
    loc = getattr(wa, "original_location", None)
    if loc is not None:
        return str(loc)
    # ORM relationship: wa.location → StorageLocation.original_location
    location = getattr(wa, "location", None)
    if location is not None:
        return getattr(location, "original_location", None)
    return None


def _get_aisle(original_location: str, location_aisle_map: dict[str, str] | None) -> str:
    """
    Derive aisle_label from original_location.

    Uses location_aisle_map if provided; otherwise applies the rsplit("-", 1)[0]
    convention consistent with warehouse_env.py and feature_engineering.py.
    """
    if location_aisle_map and original_location in location_aisle_map:
        return location_aisle_map[original_location]
    parts = original_location.rsplit("-", 1)
    return parts[0] if len(parts) == 2 else original_location


def _graph_dist(G: nx.Graph, src: str, dst: str) -> float:
    """
    Shortest-path distance between src and dst in warehouse graph G.

    Uses 'weight' edge attribute if present, otherwise unit hop count.
    Returns float('inf') if no path exists or nodes are missing.
    """
    try:
        return float(nx.shortest_path_length(G, src, dst, weight="weight"))
    except (nx.NetworkXNoPath, nx.NodeNotFound, nx.exception.NetworkXError):
        return float("inf")


def _batch_aisles(
    batch: Batch,
    wa_aisle_map: dict[int, str],
) -> set[str]:
    """Return the set of aisle labels visited by a Batch."""
    return {wa_aisle_map[wa_id] for wa_id in batch.wave_assignment_ids if wa_id in wa_aisle_map}


def _batch_score(
    batch: Batch,
    wa_aisle_map: dict[int, str],
    proba_cache: dict[str, float],
) -> float:
    """
    Score for one batch = max GBT probability across its aisles.

    Used by form_posthoc_penalty_batches to measure congestion risk.
    Returns 0.0 for an empty batch.
    """
    aisles = _batch_aisles(batch, wa_aisle_map)
    if not aisles:
        return 0.0
    probs = [proba_cache[a] for a in aisles if a in proba_cache]
    return max(probs) if probs else 0.0


# ── Condition (b) — Static penalty batching ───────────────────────────────────

def form_static_penalty_batches(
    wave_assignments: list["WaveAssignment"],
    aisle_features: dict[str, AisleFeatures],
    penalty_weight: float = 0.5,
    location_aisle_map: dict[str, str] | None = None,
) -> list[Batch]:
    """
    Seed-based batching with static congestion penalty (RQ2 condition b).

    Uses AisleFeatures.historical_blocking_rate as the congestion signal —
    NO ML predictor called.  Penalty term = λ × historical_blocking_rate.

    Algorithm
    ---------
    1. Rank wave_assignments by their aisle's historical_blocking_rate descending
       — high-risk picks become seeds for new batches.
    2. For each pick (in ranked order), assign to the batch that maximises:
           adjusted_score = travel_savings − λ × mean_blocking_rate_of_new_aisles
       where travel_savings = 1 if pick's aisle already in batch, else 0;
       mean_blocking_rate_new = historical_blocking_rate of newly added aisles.
    3. Respect TROLLEY_CAPACITY; open a new batch if no existing batch fits.

    Parameters
    ----------
    wave_assignments   : list of WaveAssignment ORM objects or stubs
    aisle_features     : aisle_label → AisleFeatures snapshot
    penalty_weight     : λ — congestion penalty weight ∈ [0, 1]
    location_aisle_map : original_location → aisle_label (optional; derived by
                         rsplit("-", 1)[0] if not provided)

    Returns
    -------
    list[Batch] — same interface as form_fcfs_batches()
    """
    if not wave_assignments:
        return []

    # ── Build per-WA index: id → (WA, aisle, qty) ────────────────────────────
    wa_aisle: dict[int, str] = {}   # wa_id → aisle_label
    wa_qty:   dict[int, int] = {}   # wa_id → quantity_to_pick

    for wa in wave_assignments:
        loc = _get_wa_location(wa)
        aisle = _get_aisle(loc, location_aisle_map) if loc else "unknown"
        wa_aisle[wa.id] = aisle
        wa_qty[wa.id]   = wa.quantity_to_pick

    # Sort WAs by aisle historical_blocking_rate descending → seeds first
    def _blocking_rate(wa: Any) -> float:
        aisle = wa_aisle.get(wa.id, "unknown")
        af = aisle_features.get(aisle)
        return af.historical_blocking_rate if af else 0.0

    sorted_was = sorted(wave_assignments, key=_blocking_rate, reverse=True)

    batches:       list[Batch] = []
    batch_aisles:  list[set[str]] = []  # parallel to batches — aisle sets

    for wa in sorted_was:
        wa_id  = wa.id
        qty    = wa_qty[wa_id]
        aisle  = wa_aisle[wa_id]
        af     = aisle_features.get(aisle)
        aisle_rate = af.historical_blocking_rate if af else 0.0

        best_score: float = float("-inf")
        best_idx:   int   = -1

        for idx, (batch, b_aisles) in enumerate(zip(batches, batch_aisles)):
            # Capacity check
            if batch.total_quantity + qty > TROLLEY_CAPACITY:
                continue

            aisle_already_in_batch = aisle in b_aisles
            travel_savings = 1.0 if aisle_already_in_batch else 0.0

            # New aisles added by this assignment
            if aisle_already_in_batch:
                mean_new_rate = 0.0
            else:
                mean_new_rate = aisle_rate

            adjusted = travel_savings - penalty_weight * mean_new_rate

            if adjusted > best_score:
                best_score = adjusted
                best_idx   = idx

        if best_idx >= 0 and best_score >= 0.0:
            # Joining this batch is beneficial (non-negative adjusted score)
            batches[best_idx].add(wa_id, qty)
            batch_aisles[best_idx].add(aisle)
        else:
            # All adjusted scores are negative (or no capacity) — seed a new batch.
            # Negative score means the congestion penalty outweighs travel savings,
            # so grouping these picks together would increase blocking risk.
            new_batch = Batch()
            new_batch.add(wa_id, qty)
            batches.append(new_batch)
            batch_aisles.append({aisle})

    return [b for b in batches if b.wave_assignment_ids]


# ── Condition (c) — Post-hoc penalty batching ─────────────────────────────────

def form_posthoc_penalty_batches(
    wave_assignments: list["WaveAssignment"],
    predictor: "CongestionPredictor",
    aisle_features: dict[str, AisleFeatures],
    location_aisle_map: dict[str, str] | None = None,
) -> list[Batch]:
    """
    Post-hoc congestion reduction via iterative pick relocation (RQ2 condition c).

    Forms FCFS batches first, then iteratively relocates individual picks
    between batches to reduce total predicted aisle congestion risk.
    Maximum 3 passes to bound computation time.

    Score function: sum over all batches of max(predicted_proba) for aisles
    in that batch.  A relocation (move pick w from batch A to batch B) is
    accepted if it strictly reduces the total score.

    Parameters
    ----------
    wave_assignments   : list of WaveAssignment ORM objects or stubs
    predictor          : trained CongestionPredictor
    aisle_features     : aisle_label → AisleFeatures snapshot
    location_aisle_map : original_location → aisle_label (optional)

    Returns
    -------
    list[Batch] — same interface as form_fcfs_batches()
    """
    if not wave_assignments:
        return []

    # ── Step 1: FCFS initial batches ──────────────────────────────────────────
    batches = form_fcfs_batches(wave_assignments)
    if len(batches) <= 1:
        return batches

    # ── Build per-WA index ────────────────────────────────────────────────────
    wa_aisle: dict[int, str] = {}
    wa_qty:   dict[int, int] = {}

    for wa in wave_assignments:
        loc  = _get_wa_location(wa)
        wa_aisle[wa.id] = _get_aisle(loc, location_aisle_map) if loc else "unknown"
        wa_qty[wa.id]   = wa.quantity_to_pick

    # ── Pre-compute predict_proba for each aisle (cached) ────────────────────
    proba_cache: dict[str, float] = {}
    for aisle, af in aisle_features.items():
        proba_cache[aisle] = predictor.predict_proba(af.to_dict())

    # Also cache for aisles with no AisleFeatures entry (default 0.0)
    for aisle in set(wa_aisle.values()):
        if aisle not in proba_cache:
            proba_cache[aisle] = 0.0

    # ── Build batch membership: wa_id → batch_idx ────────────────────────────
    wa_batch_idx: dict[int, int] = {}
    for idx, batch in enumerate(batches):
        for wa_id in batch.wave_assignment_ids:
            wa_batch_idx[wa_id] = idx

    def _total_score() -> float:
        return sum(_batch_score(b, wa_aisle, proba_cache) for b in batches)

    # ── Step 2: Iterative relocation — 3 passes ───────────────────────────────
    for _pass in range(3):
        improved = False

        for wa in wave_assignments:
            wa_id      = wa.id
            qty        = wa_qty[wa_id]
            src_idx    = wa_batch_idx.get(wa_id)
            if src_idx is None:
                continue

            src_batch = batches[src_idx]

            # Don't move if it would leave the source batch empty
            if len(src_batch.wave_assignment_ids) <= 1:
                continue

            score_before = _total_score()

            # Try relocating wa_id to every other batch
            for dst_idx, dst_batch in enumerate(batches):
                if dst_idx == src_idx:
                    continue

                # Capacity check on destination
                if dst_batch.total_quantity + qty > TROLLEY_CAPACITY:
                    continue

                # Perform relocation (temporarily)
                src_batch.wave_assignment_ids.remove(wa_id)
                src_batch.total_quantity -= qty
                dst_batch.wave_assignment_ids.append(wa_id)
                dst_batch.total_quantity += qty
                wa_batch_idx[wa_id] = dst_idx

                score_after = _total_score()

                if score_after < score_before - 1e-9:
                    # Relocation improves score — keep it
                    improved = True
                    break
                else:
                    # Revert
                    dst_batch.wave_assignment_ids.remove(wa_id)
                    dst_batch.total_quantity -= qty
                    src_batch.wave_assignment_ids.append(wa_id)
                    src_batch.total_quantity += qty
                    wa_batch_idx[wa_id] = src_idx

        if not improved:
            logger.debug(f"Post-hoc penalty: converged after pass {_pass + 1}")
            break

    return [b for b in batches if b.wave_assignment_ids]


# ── Condition (d) — ML-predictive batching [PRIMARY CONTRIBUTION] ─────────────

def form_congestion_aware_batches(
    wave_assignments: list["WaveAssignment"],
    predictor: "CongestionPredictor",
    aisle_features: dict[str, AisleFeatures],
    G: nx.Graph | None,
    penalty_weight: float = 0.5,
    location_aisle_map: dict[str, str] | None = None,
) -> list[Batch]:
    """
    Seed-based + Clarke-Wright savings batching with GBT congestion penalty (RQ2 condition d).

    This is the PRIMARY CONTRIBUTION of the DTWO framework's batching module.
    Integrates gradient-boosted tree predictions directly into the batching
    objective function to proactively reduce picker-blocking events.

    Algorithm
    ---------
    1. SEED SELECTION   — pick the WA furthest from DEPOT as the first batch seed;
                          spreads picks geographically across the warehouse.
    2. SAVINGS MATRIX   — Clarke-Wright: s(i, j) = d(depot, i) + d(depot, j) − d(i, j)
                          for all pairs of pick locations in different batches.
    3. CONGESTION PENALTY — for each candidate merge (batch_A + batch_B):
                              penalty = λ × mean(predict_proba(aisle) for aisle in
                                                 new_aisles_added_by_merge)
                          predict_proba() called at most once per aisle (cached).
    4. ADJUSTED SAVINGS — adjusted_s(i, j) = s(i, j) − penalty
    5. MERGE RULE       — accept merge if adjusted_s > 0 AND combined quantity
                          ≤ TROLLEY_CAPACITY.  Repeat until no profitable merge.

    Design constraints
    ------------------
    - predict_proba() called at most once per aisle label (dict cache).
    - No DB queries inside this function.
    - If G is None, falls back to form_fcfs_batches() (no savings computation).
    - Returns list[Batch] with the same external interface as form_fcfs_batches().

    Parameters
    ----------
    wave_assignments   : list of WaveAssignment ORM objects or stubs
    predictor          : trained CongestionPredictor
    aisle_features     : aisle_label → AisleFeatures snapshot
    G                  : warehouse NetworkX graph (nodes = location codes + DEPOT)
    penalty_weight     : λ — congestion penalty weight ∈ [0, 1]
    location_aisle_map : original_location → aisle_label (optional)

    Returns
    -------
    list[Batch] — same interface as form_fcfs_batches()
    """
    if not wave_assignments:
        return []

    # ── G=None fallback ───────────────────────────────────────────────────────
    if G is None:
        logger.warning(
            "form_congestion_aware_batches: G=None — falling back to FCFS "
            "(no savings computation possible without warehouse graph)"
        )
        return form_fcfs_batches(wave_assignments)

    from agents.routing import DEPOT  # avoid circular import at module level

    # ── Build per-WA index ────────────────────────────────────────────────────
    wa_loc:   dict[int, str] = {}    # wa_id → original_location
    wa_aisle: dict[int, str] = {}    # wa_id → aisle_label
    wa_qty:   dict[int, int] = {}    # wa_id → quantity_to_pick

    for wa in wave_assignments:
        loc = _get_wa_location(wa)
        if loc is None:
            loc = DEPOT   # fallback — place near depot if location unknown
        wa_loc[wa.id]   = loc
        wa_aisle[wa.id] = _get_aisle(loc, location_aisle_map)
        wa_qty[wa.id]   = wa.quantity_to_pick

    # ── Pre-compute predict_proba for each aisle (cached) ─────────────────────
    proba_cache: dict[str, float] = {}
    for aisle, af in aisle_features.items():
        proba_cache[aisle] = predictor.predict_proba(af.to_dict())

    for aisle in set(wa_aisle.values()):
        if aisle not in proba_cache:
            proba_cache[aisle] = 0.0   # no features available → treat as low risk

    # ── Pre-compute distance matrix (one Dijkstra pass per unique location) ───
    # Running nx.shortest_path_length inside the O(n²) savings loop is O(n²·V·log V).
    # Instead, run Dijkstra once from each unique source: O(k·(V·log V + E))
    # where k = number of unique pick locations + DEPOT (typically k ≈ n ≤ 200).
    # Dict lookup inside the savings loop is then O(1).
    unique_locs = set(wa_loc.values()) | {DEPOT}
    dist_matrix: dict[str, dict[str, float]] = {}
    for src in unique_locs:
        try:
            lengths = nx.single_source_dijkstra_path_length(G, src, weight="weight")
            dist_matrix[src] = dict(lengths)
        except (nx.NodeNotFound, nx.exception.NetworkXError):
            dist_matrix[src] = {}

    def _dist(a: str, b: str) -> float:
        return dist_matrix.get(a, {}).get(b, float("inf"))

    # ── Seed selection: furthest WA from DEPOT starts first batch ─────────────
    seed_wa = max(
        wave_assignments,
        key=lambda wa: _dist(DEPOT, wa_loc.get(wa.id, DEPOT)),
    )

    # ── Initialise: one batch per WA (Clarke-Wright start state) ─────────────
    # Each WA starts on its own "route" — merged by savings below
    wa_ids_list = [wa.id for wa in wave_assignments]

    # Map: wa_id → batch_idx (which batch this pick currently belongs to)
    wa_to_batch: dict[int, int] = {wa_id: i for i, wa_id in enumerate(wa_ids_list)}

    batches: list[Batch] = []
    for wa in wave_assignments:
        b = Batch()
        b.add(wa.id, wa_qty[wa.id])
        batches.append(b)

    # ── Compute all pairwise savings (O(n²) dict lookups) ─────────────────────
    # savings_list: (raw_cw_savings, idx_i, idx_j) — penalty computed at merge time
    savings_list: list[tuple[float, int, int]] = []

    n = len(wave_assignments)
    for i in range(n):
        wa_i  = wave_assignments[i]
        loc_i = wa_loc[wa_i.id]
        d_di  = _dist(DEPOT, loc_i)

        for j in range(i + 1, n):
            wa_j  = wave_assignments[j]
            loc_j = wa_loc[wa_j.id]
            d_dj  = _dist(DEPOT, loc_j)
            d_ij  = _dist(loc_i, loc_j)

            cw_savings = d_di + d_dj - d_ij

            if cw_savings <= 0.0:
                # Merging increases travel — skip before computing penalty
                continue

            savings_list.append((cw_savings, i, j))

    # Sort by raw savings descending (penalty computed lazily at merge time)
    savings_list.sort(key=lambda t: t[0], reverse=True)

    # ── Greedy merge loop ─────────────────────────────────────────────────────
    for cw_savings, i, j in savings_list:
        wa_i = wave_assignments[i]
        wa_j = wave_assignments[j]

        batch_i_idx = wa_to_batch[wa_i.id]
        batch_j_idx = wa_to_batch[wa_j.id]

        if batch_i_idx == batch_j_idx:
            continue   # already in the same batch

        batch_i = batches[batch_i_idx]
        batch_j = batches[batch_j_idx]

        # Capacity check
        if batch_i.total_quantity + batch_j.total_quantity > TROLLEY_CAPACITY:
            continue

        # Congestion penalty: aisles added by merging batch_j into batch_i
        aisles_i = _batch_aisles(batch_i, wa_aisle)
        aisles_j = _batch_aisles(batch_j, wa_aisle)
        new_aisles = aisles_i.symmetric_difference(aisles_j)

        if new_aisles:
            mean_prob = sum(proba_cache.get(a, 0.0) for a in new_aisles) / len(new_aisles)
        else:
            mean_prob = 0.0

        penalty = penalty_weight * mean_prob
        adjusted_savings = cw_savings - penalty

        if adjusted_savings <= 0.0:
            continue   # merge rejected by congestion penalty

        # ── Merge batch_j into batch_i ────────────────────────────────────
        for wa_id in batch_j.wave_assignment_ids:
            batch_i.add(wa_id, wa_qty[wa_id])
            wa_to_batch[wa_id] = batch_i_idx

        # Invalidate batch_j (empty it — will be filtered at return)
        batch_j.wave_assignment_ids = []
        batch_j.total_quantity = 0

    return [b for b in batches if b.wave_assignment_ids]


# ── Helper: build AisleFeatures snapshot for one wave ─────────────────────────

def compute_aisle_features_snapshot(
    wave_assignments: list["WaveAssignment"],
    aisle_segment_map: dict[str, int],
    historical_blocking_rates: dict[str, float],
    sku_densities: dict[str, float],
    cross_aisle_proximities: dict[str, float],
    time_since_release_s: float,
    location_aisle_map: dict[str, str],
) -> dict[str, AisleFeatures]:
    """
    Build a per-aisle AisleFeatures snapshot for all aisles touched by this wave.

    Called once per wave at batching time — result passed to all four batching
    functions.  No DB queries inside; all lookup data is passed as arguments.

    At batching time:
      occupancy            = 0  (no pickers have entered any aisle yet)
      active_pickers_radius = 0  (no pickers have departed the depot yet)

    Both will update in real time during S09 simulation integration as pickers
    begin their tours and trigger CongestionLog events.

    Parameters
    ----------
    wave_assignments         : list of WaveAssignment ORM objects or stubs
    aisle_segment_map        : aisle_label → aisle_segment_id (from DB)
    historical_blocking_rates: aisle_label → fraction of CongestionLog rows where
                               was_blocked=True (global over full dataset)
    sku_densities            : aisle_label → distinct products / storage locations
    cross_aisle_proximities  : aisle_label → distance (cm) to nearest corridor
    time_since_release_s     : simulation clock at wave release (seconds)
    location_aisle_map       : original_location → aisle_label

    Returns
    -------
    dict[str, AisleFeatures] — aisle_label → AisleFeatures snapshot
                               for every aisle touched by this wave
    """
    wave_size = len(wave_assignments)

    # Discover all aisles touched by this wave
    touched_aisles: set[str] = set()
    for wa in wave_assignments:
        loc = _get_wa_location(wa)
        if loc:
            aisle = _get_aisle(loc, location_aisle_map)
            touched_aisles.add(aisle)

    snapshot: dict[str, AisleFeatures] = {}
    for aisle in touched_aisles:
        snapshot[aisle] = AisleFeatures(
            occupancy=0,                   # no pickers in aisles yet
            wave_size=wave_size,
            time_since_release_s=time_since_release_s,
            active_pickers_radius=0,       # no pickers have departed yet
            sku_density=sku_densities.get(aisle, 0.0),
            cross_aisle_proximity=cross_aisle_proximities.get(aisle, 0.0),
            historical_blocking_rate=historical_blocking_rates.get(aisle, 0.0),
        )

    logger.debug(
        f"compute_aisle_features_snapshot: wave_size={wave_size}, "
        f"aisles_touched={len(touched_aisles)}, t={time_since_release_s:.1f}s"
    )
    return snapshot
