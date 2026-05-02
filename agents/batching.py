"""
DTWO Order Batching — FCFS Baseline + Congestion-Aware Strategies
==================================================================
Four batching conditions for the RQ2 ablation study:

  (a) form_fcfs_batches             — FCFS baseline (S05)
  (b) form_static_penalty_batches   — seed-based, static congestion penalty
  (c) form_posthoc_penalty_batches  — FCFS first, then swap-based refinement
  (d) form_congestion_aware_batches — seed + CW savings + GBT penalty [PRIMARY]

All four functions return list[Batch] with the same external interface.
No DB queries inside any batching function — all data is passed as arguments.

Trolley capacity: 27 items (thesis-overview.md).
One batch → one picker tour → one SimPy picker process.

Congestion penalty weight λ ∈ [0, 1]:
  λ=0.0  — pure savings / travel optimisation (no congestion awareness)
  λ=1.0  — pure congestion avoidance (ignores travel savings)
  λ=0.5  — balanced default used in comparison table

Workload balance weight β (S12 addition):
  β=0.0  — no balance penalty (backward-compatible default for all functions)
  β>0    — penalises batch-size divergence using the composite objective:

               Cost = Travel_Distance + β × Workload_Variance_Penalty

  β is universally normalised to [0, 1] for ALL four batching functions.
  form_congestion_aware_batches auto-scales internally via
  CW_DISTANCE_SCALE_FACTOR (3000 cm).

  NOTE (S12 v3): item-count and WA-count excess penalties are algebraically
  zero in the footwear dataset because all WAs have quantityToPick=1, making
  target_wa = TROLLEY_CAPACITY = 27 and excess_frac = 0 for every valid merge.
  form_congestion_aware_batches now uses a depot-distance deviation penalty
  instead, which targets the real cause of route-length variance: CW's
  tendency to cluster far-zone WAs into same-zone batches.

  Recommended starting range: β ∈ [0.1, 0.8] for all functions.
  β=0.5 is a balanced default; increase toward 1.0 to prioritise labour
  balance over travel savings.

Public monitoring utilities added in S12:
  workload_imbalance_score(batches) — normalised std dev of batch sizes
  gini_imbalance_score(batches)     — Gini coefficient of batch workloads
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

# Auto-scaling factor for the CW balance penalty (S12).
# Bridges the unit gap between CW savings (hundreds–thousands of cm) and the
# normalised variance term (dimensionless, typically ≪ 1).
# Chosen as the approximate average warehouse cross-aisle travel distance.
# Effect: balance_weight=0.5 → effective penalty ≈ 1500 cm per unit of
# normalised variance increase — comparable to a medium-range CW saving.
CW_DISTANCE_SCALE_FACTOR: float = 3000.0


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


# ── S12: Workload balance monitoring utilities ────────────────────────────────

def workload_imbalance_score(batches: list[Batch]) -> float:
    """
    Population standard deviation of batch quantities, normalised by TROLLEY_CAPACITY.

    Interpretation
    --------------
    0.0 — perfect balance: all batches have exactly the same number of items.
    1.0 — theoretical maximum (one full trolley, rest empty).

    Use this metric to:
      1. Audit batch quality after each batching function call.
      2. Compare conditions in the RQ2 ablation table.
      3. Tune ``balance_weight`` (β): if this value is large, increase β until
         it drops to an acceptable level without sacrificing too many savings.

    Parameters
    ----------
    batches : list[Batch]
        Output of any ``form_*_batches`` function (empty batches are ignored).

    Returns
    -------
    float ∈ [0, 1]
    """
    sizes = [b.total_quantity for b in batches if b.wave_assignment_ids]
    n = len(sizes)
    if n <= 1:
        return 0.0
    mean = sum(sizes) / n
    variance = sum((s - mean) ** 2 for s in sizes) / n   # population variance
    return math.sqrt(variance) / TROLLEY_CAPACITY


def gini_imbalance_score(batches: list[Batch]) -> float:
    """
    Gini coefficient of batch pick-quantities (workload inequality measure).

    Interpretation
    --------------
    0.0 — perfect equality: every picker carries the same number of items.
    1.0 — maximum inequality: one picker carries everything.

    The Gini coefficient is more robust than std dev to outlier batches
    (e.g., one runaway 27-item batch while all others have 1–2 items).
    Use it as a complementary diagnostic alongside workload_imbalance_score().

    Algorithm
    ---------
    Closed-form O(n log n) formula for sorted values x₁ ≤ x₂ ≤ … ≤ xₙ:

        G = (2 · Σᵢ (i · xᵢ) / (n · Σxᵢ)) − (n+1)/n

    where i is 1-indexed.  Equivalent to the area-ratio definition.

    Parameters
    ----------
    batches : list[Batch]

    Returns
    -------
    float ∈ [0, 1)
    """
    sizes = sorted(b.total_quantity for b in batches if b.wave_assignment_ids)
    n = len(sizes)
    total = sum(sizes)
    if n <= 1 or total == 0:
        return 0.0
    # 1-indexed weighted sum
    weighted = sum((i + 1) * s for i, s in enumerate(sizes))  # i=0-indexed, so i+1=1-indexed
    return (2.0 * weighted) / (n * total) - (n + 1) / n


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
    if loc:          # truthy check: rejects None AND empty string ""
        return str(loc)
    # ORM relationship: wa.location → StorageLocation.original_location
    location = getattr(wa, "location", None)
    if location is not None:
        return getattr(location, "original_location", None) or None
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


# ── S12: Online workload variance tracker ─────────────────────────────────────

class _WorkloadTracker:
    """
    Online O(1) tracker for batch-size variance during the CW merge loop.

    Maintains three sufficient statistics — n, total, sum_sq — that allow
    both the current variance AND the incremental change from a hypothetical
    merge to be computed in constant time, avoiding an O(n) pass through all
    active batches on every merge candidate evaluation.

    Mathematical foundation
    -----------------------
    For n values {xₖ} with population variance σ²:
        σ² = (Σxₖ²)/n  −  (Σxₖ/n)²  =  sum_sq/n  −  mean²

    When batch_i (size sᵢ) and batch_j (size sⱼ) are merged:
        n_new      = n − 1                  (one fewer batch)
        total_new  = total                  (total items unchanged)
        sum_sq_new = sum_sq − sᵢ² − sⱼ² + (sᵢ+sⱼ)²
                   = sum_sq + 2·sᵢ·sⱼ      (cross-term identity)
        mean_new   = total / (n − 1)
        σ²_new     = sum_sq_new/n_new − mean_new²

    Δσ² = σ²_new − σ²_current  (positive → more imbalanced; negative → more balanced)

    The balance penalty in form_congestion_aware_batches uses max(0, Δσ²) so
    that only imbalance-worsening merges incur a cost.  Merges that REDUCE
    imbalance (Δσ² < 0) receive no additional bonus — the CW savings already
    favour them.

    Parameters
    ----------
    initial_sizes : list[int]
        ``total_quantity`` for every active batch at tracker initialisation.

    Example
    -------
    >>> t = _WorkloadTracker([5, 5, 5, 5])
    >>> t.std  # 0.0 — perfect balance
    0.0
    >>> t.delta_variance_on_merge(5, 5)  # two equal-size batches: creates imbalance
    # positive, because mean increases while merged batch stays at target
    """

    def __init__(self, initial_sizes: list[int]) -> None:
        self.n:      int   = len(initial_sizes)
        self.total:  int   = sum(initial_sizes)
        self.sum_sq: float = sum(float(s) ** 2 for s in initial_sizes)

    @property
    def mean(self) -> float:
        """Mean batch size across currently active batches."""
        return self.total / max(self.n, 1)

    @property
    def variance(self) -> float:
        """Population variance of batch sizes. 0.0 for ≤ 1 active batch."""
        if self.n <= 1:
            return 0.0
        return max(0.0, self.sum_sq / self.n - (self.total / self.n) ** 2)

    @property
    def std(self) -> float:
        """Population standard deviation of batch sizes (items)."""
        return math.sqrt(self.variance)

    def delta_variance_on_merge(self, s_i: int, s_j: int) -> float:
        """
        Compute σ²_after − σ²_before if batch_i and batch_j were merged.

        O(1).  Does NOT modify tracker state; call apply_merge() separately
        once the merge is accepted.

        Parameters
        ----------
        s_i, s_j : int — total_quantity of the two candidate batches.

        Returns
        -------
        float
            Positive: merge increases imbalance (penalise).
            Negative: merge reduces imbalance (no penalty applied).
        """
        n_new = self.n - 1
        if n_new <= 0:
            return 0.0
        # Cross-term identity: (sᵢ+sⱼ)² − sᵢ² − sⱼ² = 2·sᵢ·sⱼ
        sum_sq_new = self.sum_sq + 2.0 * s_i * s_j
        mean_new   = self.total / n_new   # total unchanged
        var_new    = max(0.0, sum_sq_new / n_new - mean_new ** 2)
        return var_new - self.variance

    def apply_merge(self, s_i: int, s_j: int) -> None:
        """
        Update tracker state after accepting a merge of two batches.

        Must be called AFTER the merge is accepted and BEFORE the next
        candidate evaluation.  Use pre-merge sizes (before add() calls).

        O(1).
        """
        self.n      -= 1
        self.sum_sq += 2.0 * s_i * s_j
        # self.total is unchanged — items are redistributed, not created/removed


# ── Condition (b) — Static penalty batching ───────────────────────────────────

def form_static_penalty_batches(
    wave_assignments: list["WaveAssignment"],
    aisle_features: dict[str, AisleFeatures],
    penalty_weight: float = 0.5,
    location_aisle_map: dict[str, str] | None = None,
    balance_weight: float = 0.0,
) -> list[Batch]:
    """
    Seed-based batching with static congestion penalty (RQ2 condition b).

    Uses AisleFeatures.historical_blocking_rate as the congestion signal —
    NO ML predictor called.  Penalty term = λ × historical_blocking_rate.

    S12 addition — composite objective with workload balance
    --------------------------------------------------------
    When ``balance_weight`` (β) > 0, the assignment score becomes:

        adjusted_score = travel_savings
                         − penalty_weight  × mean_blocking_rate_new_aisles
                         − balance_weight  × excess_load_fraction

    where ``excess_load_fraction`` measures how much a candidate batch's
    projected size exceeds the target balanced size:

        target_mean_qty    = total_items / ceil(total_items / TROLLEY_CAPACITY)
        excess_load_fraction = max(0, (candidate_size + new_qty − target_mean_qty)
                                      / TROLLEY_CAPACITY)   ∈ [0, 1]

    The target is fixed at wave start (not updated as batches form), which
    avoids instability from a moving mean and keeps the penalty O(1) per pick.

    Calibration guidance
    --------------------
    ``balance_weight`` and ``penalty_weight`` share the same [0, 1] scale:
      β = 0.0  — no balance enforcement (original behaviour)
      β = 0.1  — mild: ~10 % of the maximum congestion penalty
      β = 0.3  — moderate: comparable to a medium congestion signal
      β = 0.5  — strong: same weight as ``penalty_weight`` default

    Algorithm
    ---------
    1. Rank wave_assignments by their aisle's historical_blocking_rate descending
       — high-risk picks become seeds for new batches.
    2. For each pick (in ranked order), assign to the batch that maximises the
       composite score above (now three terms, not two).
    3. Respect TROLLEY_CAPACITY; open a new batch if no existing batch fits.

    Parameters
    ----------
    wave_assignments   : list of WaveAssignment ORM objects or stubs
    aisle_features     : aisle_label → AisleFeatures snapshot
    penalty_weight     : λ — congestion penalty weight ∈ [0, 1]
    location_aisle_map : original_location → aisle_label (optional; derived by
                         rsplit("-", 1)[0] if not provided)
    balance_weight     : β — workload imbalance penalty weight ∈ [0, 1].
                         0.0 = no balance enforcement (original behaviour).
                         Start tuning at β = 0.2 and increase until
                         workload_imbalance_score() drops below ~0.3.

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

    # ── S12: Pre-compute target balanced batch size ───────────────────────────
    # Fixed upfront so the penalty is stable and O(1) inside the assignment loop.
    # n_expected_batches = minimum number of trolleys needed to carry all items.
    total_items: int = sum(wa_qty.values())
    n_expected:  int = max(1, math.ceil(total_items / TROLLEY_CAPACITY))
    target_mean_qty: float = total_items / n_expected

    logger.debug(
        "form_static_penalty_batches: total_items=%d | n_expected=%d | "
        "target_mean_qty=%.1f | balance_weight=%.3f",
        total_items, n_expected, target_mean_qty, balance_weight,
    )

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
            # ── Hard capacity constraint ─────────────────────────────────────
            if batch.total_quantity + qty > TROLLEY_CAPACITY:
                continue

            aisle_already_in_batch = aisle in b_aisles
            travel_savings = 1.0 if aisle_already_in_batch else 0.0

            # Congestion penalty — only for newly added aisles
            mean_new_rate = 0.0 if aisle_already_in_batch else aisle_rate

            # ── S12: Workload balance penalty ────────────────────────────────
            # excess_load_fraction ∈ [0, 1]: how far the candidate batch would
            # exceed the target mean size, normalised by TROLLEY_CAPACITY.
            # Penalises making already-large batches even larger.
            projected_qty   = batch.total_quantity + qty
            excess_load_frac = max(
                0.0,
                (projected_qty - target_mean_qty) / TROLLEY_CAPACITY,
            )

            # Composite score (S12):
            #   adjusted = travel_savings
            #              − penalty_weight × congestion_term
            #              − balance_weight × workload_excess_term
            adjusted = (
                travel_savings
                - penalty_weight * mean_new_rate
                - balance_weight * excess_load_frac
            )

            if adjusted > best_score:
                best_score = adjusted
                best_idx   = idx

        if best_idx >= 0 and best_score >= 0.0:
            # Joining this batch is beneficial under the composite objective
            batches[best_idx].add(wa_id, qty)
            batch_aisles[best_idx].add(aisle)
        else:
            # All scores negative or no capacity → seed a new batch.
            # With balance_weight > 0, this triggers more often for large existing
            # batches, naturally spreading picks across more, smaller batches.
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
    balance_weight: float = 0.0,
) -> list[Batch]:
    """
    Post-hoc congestion reduction via iterative pick relocation (RQ2 condition c).

    Forms FCFS batches first, then iteratively relocates individual picks
    between batches to reduce total predicted aisle congestion risk.
    Maximum 3 passes to bound computation time.

    Score function (composite):
        total_score = Σ_b congestion_score(b)
                      + balance_weight × workload_imbalance_score(batches)

    A relocation (move pick w from batch A to batch B) is accepted if it
    strictly reduces the composite total score.

    Parameters
    ----------
    wave_assignments   : list of WaveAssignment ORM objects or stubs
    predictor          : trained CongestionPredictor
    aisle_features     : aisle_label → AisleFeatures snapshot
    location_aisle_map : original_location → aisle_label (optional)
    balance_weight     : β — workload imbalance penalty weight ∈ [0, 1].
                         0.0 = pure congestion minimisation (original behaviour).
                         Higher values bias relocations toward balancing batch
                         sizes at the cost of some congestion reduction.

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
        cong_score = sum(_batch_score(b, wa_aisle, proba_cache) for b in batches)
        bal_score  = workload_imbalance_score(batches) if balance_weight > 0.0 else 0.0
        return cong_score + balance_weight * bal_score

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
    balance_weight: float = 0.0,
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
                              cong_penalty = λ × mean(predict_proba(aisle) for aisle in
                                                      new_aisles_added_by_merge)
                          predict_proba() called at most once per aisle (cached).
    4. BALANCE PENALTY  — when balance_weight (β) > 0, penalises merges that
                          create same-zone batches (all WAs far from DEPOT or all
                          near DEPOT), which are the real driver of picker
                          completion-time variance.  WA-count and item-count
                          excess penalties both collapse to zero in this dataset
                          because all WAs have qty=1, so target_wa = TROLLEY_
                          CAPACITY and no merge ever overshoots it.

                          The depot-distance deviation penalty directly targets
                          route-length variance across pickers:

                              mean_dist_merged = (sum_dist_i + sum_dist_j)
                                                 / (|WAs_i| + |WAs_j|)
                              deviation_frac   = |mean_dist_merged − μ_global|
                                                 / μ_global
                              bal_penalty      = β × CW_DISTANCE_SCALE_FACTOR
                                                 × deviation_frac

                          μ_global = mean depot-distance across ALL WAs in the
                          wave.  A FAR-FAR merge has mean_dist >> μ → high
                          penalty.  A FAR-NEAR merge has mean_dist ≈ μ → zero
                          penalty.  This steers CW towards mixed-zone batches.
    5. ADJUSTED SAVINGS — adjusted_s = cw_savings − cong_penalty − bal_penalty
    6. MERGE RULE       — accept merge if adjusted_s > 0 AND combined quantity
                          ≤ TROLLEY_CAPACITY.  Repeat until no profitable merge.

    Design constraints
    ------------------
    - predict_proba() called at most once per aisle label (dict cache).
    - _WorkloadTracker updates in O(1) per merge via cross-term identity.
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
    balance_weight     : β — workload imbalance penalty weight ∈ [0, 1].
                         0.0 = pure congestion-aware CW (original behaviour).
                         Internally auto-scaled by CW_DISTANCE_SCALE_FACTOR so
                         the penalty is expressed in cm — the same units as
                         cw_savings — without any caller-side conversion.
                         β=0.5 is a recommended starting point; β=0.8 strongly
                         prioritises workload balance over travel savings.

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
        """Graph shortest-path distance, with Euclidean fallback.

        Mirrors the fallback in plan_route_to() — if no graph path exists
        (e.g. graph disconnected, node missing), use Euclidean straight-line
        distance from node (x, y) coordinates.  This keeps CW savings finite
        and consistent with the distances the simulation actually measures.
        """
        d = dist_matrix.get(a, {}).get(b, float("inf"))
        if d == float("inf"):
            import math as _math
            a_data = G.nodes.get(a, {})
            b_data = G.nodes.get(b, {})
            if a_data and b_data:
                d = _math.sqrt(
                    (b_data.get("x", 0.0) - a_data.get("x", 0.0)) ** 2
                    + (b_data.get("y", 0.0) - a_data.get("y", 0.0)) ** 2
                )
            else:
                d = 0.0   # node not in graph at all — treat as co-located
        return d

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

    # ── Balance penalty pre-computation (S12 v3 — depot-distance deviation) ──
    # Root-cause analysis of the footwear dataset revealed that ALL WAs have
    # quantityToPick=1.  This makes item-count AND WA-count excess penalties
    # algebraically identical and always zero, because:
    #
    #   target_wa = total_WAs / ceil(total_items / TROLLEY_CAPACITY)
    #             = total_WAs / ceil(total_WAs / 27)
    #             ≈ 27   (when qty_per_WA = 1)
    #
    # Any valid merge produces projected_wa ≤ 27 = target_wa → excess_frac = 0.
    #
    # The ACTUAL driver of wave_balance_score variance is route-distance variance:
    # CW groups far-zone WAs together (high savings) and near-zone WAs together
    # (lower savings), creating "slow far pickers" and "fast near pickers".
    #
    # Fix: penalise merges whose mean depot-distance deviates from the global
    # mean.  FAR-FAR and NEAR-NEAR merges are penalised; FAR-NEAR merges are not.
    # Tracked in O(1) per merge via per-batch `sum_dist` accumulator.
    _mean_dist_global: float
    if balance_weight > 0.0:
        dist_depot_map: dict[int, float] = {
            wa_id: _dist(DEPOT, wa_loc[wa_id]) for wa_id in wa_loc
        }
        _mean_dist_global = (
            sum(dist_depot_map.values()) / len(dist_depot_map)
            if dist_depot_map else 1.0
        )
        # Per-batch accumulator: batch_sum_dist[batch_idx] = Σ d(DEPOT, loc_k)
        batch_sum_dist: list[float] = [
            dist_depot_map[wa.id] for wa in wave_assignments
        ]
        # ── DIAGNOSTIC (one-shot) — remove after confirming penalty is non-zero
        import os as _os
        if _os.environ.get("DTWO_BALANCE_DIAG"):
            _sample_locs  = list(wa_loc.values())[:5]
            _sample_wids  = list(wa_loc.keys())[:5]
            _sample_dists = [dist_depot_map[wid] for wid in _sample_wids]
            _n_inf = sum(1 for v in dist_depot_map.values() if v == float("inf"))
            _n_zero = sum(1 for v in dist_depot_map.values() if v == 0.0)
            print(
                f"\n[BALANCE DIAG] n_was={len(wa_loc)}  "
                f"_mean_dist_global={_mean_dist_global:.2f} cm  "
                f"balance_weight={balance_weight:.4f}\n"
                f"  sample locs : {_sample_locs}\n"
                f"  sample dists: {[f'{d:.1f}' for d in _sample_dists]}\n"
                f"  dist_range  : {min(dist_depot_map.values()):.1f} – "
                f"{max(dist_depot_map.values()):.1f} cm\n"
                f"  n_inf={_n_inf}  n_zero={_n_zero}  "
                f"graph_nodes={G.number_of_nodes()}  DEPOT_in_G={DEPOT in G}",
                flush=True,
            )
    else:
        _mean_dist_global = 1.0   # unused when balance_weight == 0
        batch_sum_dist = []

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

    # ── DIAGNOSTIC: log savings range before merge loop ──────────────────────
    import os as _os2
    if _os2.environ.get("DTWO_BALANCE_DIAG") and balance_weight > 0.0 and savings_list:
        _top5 = [f"{s:.1f}" for s, _, _ in savings_list[:5]]
        _bot5 = [f"{s:.1f}" for s, _, _ in savings_list[-5:]]
        print(
            f"[SAVINGS DIAG] n_pairs={len(savings_list)}  "
            f"top5={_top5}  bot5={_bot5}  "
            f"max_bal_penalty_possible={balance_weight * CW_DISTANCE_SCALE_FACTOR:.1f} cm",
            flush=True,
        )

    # ── Greedy merge loop ─────────────────────────────────────────────────────
    _diag_merges = 0   # count merges for diagnostic
    _diag_blocks = 0   # count penalty-blocked merges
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

        cong_penalty = penalty_weight * mean_prob

        # Balance penalty (S12 v3): depot-distance deviation.
        # Penalises merges that produce same-zone batches (all WAs far or all
        # near the DEPOT), which are the root cause of route-length variance.
        #
        #   merged_mean_dist = (sum_dist_i + sum_dist_j) / (n_i + n_j)
        #   deviation_frac   = |merged_mean_dist − μ_global| / μ_global
        #   bal_penalty      = β × CW_DISTANCE_SCALE_FACTOR × deviation_frac
        #
        # FAR-FAR merge: mean_dist >> μ → large penalty.
        # FAR-NEAR merge: mean_dist ≈ μ → near-zero penalty.
        # NEAR-NEAR merge: mean_dist << μ → moderate penalty.
        # This steers CW towards geographically mixed batches without requiring
        # any caller-side unit conversion (penalty is already in cm).
        #
        # Penalty magnitudes (deviation_frac=0.75, typical far-zone batch):
        #   β_raw=300 cm  → 225 cm   (mild steering)
        #   β_raw=800 cm  → 600 cm   (moderate — blocks far-zone merges with
        #                              CW savings < 600 cm)
        #   β_raw=1500 cm → 1125 cm  (strong — only high-savings merges survive)
        if balance_weight > 0.0:
            n_i = len(batch_i.wave_assignment_ids)
            n_j = len(batch_j.wave_assignment_ids)
            merged_mean_dist = (
                (batch_sum_dist[batch_i_idx] + batch_sum_dist[batch_j_idx])
                / (n_i + n_j)
            )
            deviation_frac = (
                abs(merged_mean_dist - _mean_dist_global) / _mean_dist_global
                if _mean_dist_global > 0 else 0.0
            )
            bal_penalty = balance_weight * CW_DISTANCE_SCALE_FACTOR * deviation_frac
        else:
            bal_penalty = 0.0

        adjusted_savings = cw_savings - cong_penalty - bal_penalty

        if adjusted_savings <= 0.0:
            _diag_blocks += 1
            continue   # merge rejected by combined penalty

        _diag_merges += 1

        # ── Merge batch_j into batch_i ────────────────────────────────────
        for wa_id in batch_j.wave_assignment_ids:
            batch_i.add(wa_id, wa_qty[wa_id])
            wa_to_batch[wa_id] = batch_i_idx

        # Update the depot-distance accumulator for the surviving batch
        if balance_weight > 0.0:
            batch_sum_dist[batch_i_idx] += batch_sum_dist[batch_j_idx]

        # Invalidate batch_j (empty it — will be filtered at return)
        batch_j.wave_assignment_ids = []
        batch_j.total_quantity = 0

    # ── DIAGNOSTIC: merge summary ─────────────────────────────────────────────
    import os as _os3
    if _os3.environ.get("DTWO_BALANCE_DIAG") and balance_weight > 0.0:
        final_batches = [b for b in batches if b.wave_assignment_ids]
        print(
            f"[MERGE DIAG]  merges_accepted={_diag_merges}  "
            f"merges_blocked_by_penalty={_diag_blocks}  "
            f"final_n_batches={len(final_batches)}",
            flush=True,
        )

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
