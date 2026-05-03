"""
DTWO Wave Release Strategies
==============================
Models wave release strategies used in RQ4 experiments.

S06 implements the two fixed-interval baselines:
  - fixed_10min  : release one wave every 10 minutes
  - fixed_20min  : release one wave every 20 minutes

S14 adds:
  - threshold_adaptive : queue-depth trigger
  - dt_adaptive        : digital-twin state-informed (PRIMARY CONTRIBUTION)

Also contains the full shift-level simulator for RQ4:
  - generate_order_arrivals() — demand profile generators
  - run_shift_simulation()    — 8-hour shift loop
  - gini_coefficient()        — labor fairness metric
  - cliffs_delta()            — effect size statistic
  - STRATEGIES dict           — strategy name → function

For RQ1–RQ3 experiments, all assignments for a given wave are
released at time 0 (single-wave mode — pass interval_minutes=0
or call get_wave_batches_fixed with all assignments in one group).

Usage (RQ4 shift-level simulation):
    from simulation.wave_release import (
        generate_order_arrivals, STRATEGIES,
        gini_coefficient, cliffs_delta, run_shift_simulation,
    )
    ...
"""
from __future__ import annotations

import enum
import heapq
import logging
import random
from typing import TYPE_CHECKING, Callable

import networkx as nx

from agents.batching import TROLLEY_CAPACITY, form_fcfs_batches
from simulation.layout_generator import (
    LayoutConfig,
    generate_synthetic_wave,
)
from simulation.warehouse_env import run_wave_simulation

if TYPE_CHECKING:
    from db.models import WaveAssignment

logger = logging.getLogger("dtwo.simulation.wave_release")


# ══════════════════════════════════════════════════════════════════════════════
# S06 — Fixed-interval baseline (preserved from original implementation)
# ══════════════════════════════════════════════════════════════════════════════

class WaveReleaseStrategy(str, enum.Enum):
    """
    Enumeration of supported wave release strategies.

    FIXED_10MIN and FIXED_20MIN are fully implemented in S06.
    ADAPTIVE is a placeholder — implemented in S14.
    """
    FIXED_10MIN = "fixed_10min"
    FIXED_20MIN = "fixed_20min"
    ADAPTIVE    = "adaptive"    # placeholder — implemented in S12/S14


WAVE_RELEASE_INTERVALS: dict[str, float] = {
    WaveReleaseStrategy.FIXED_10MIN: 10.0,
    WaveReleaseStrategy.FIXED_20MIN: 20.0,
}


def get_wave_batches_fixed(
    all_wave_assignments: list["WaveAssignment"],
    interval_minutes: float,
    sim_start_time_s: float = 0.0,
) -> list[tuple[float, list["WaveAssignment"]]]:
    """
    Split wave assignments into batches released at fixed intervals.

    Wave assignments are grouped by their wave_id (each unique wave_id = one
    release). Releases are spaced by `interval_minutes × 60` seconds,
    starting at `sim_start_time_s`.

    This implements the RQ4 Fixed-10min and Fixed-20min baselines.
    For RQ1–RQ3 experiments (single-wave mode), pass all assignments
    for one wave and interval_minutes=0 to get a single release at time 0.

    Parameters
    ----------
    all_wave_assignments : list[WaveAssignment]
        Wave assignments to schedule. Grouped by `wa.wave_id`.
    interval_minutes : float
        Time between consecutive wave releases in minutes (10.0 or 20.0).
    sim_start_time_s : float
        Simulation clock time (seconds) at which the first wave is released.
        Default: 0.0 (start of simulation).

    Returns
    -------
    list[tuple[float, list[WaveAssignment]]]
        Sorted list of (release_time_s, assignments) tuples.
        One tuple per unique wave_id encountered in input.
        Release times are: sim_start_time_s + i × interval_minutes × 60.
    """
    if not all_wave_assignments:
        logger.warning("get_wave_batches_fixed called with empty assignment list")
        return []

    wave_groups: dict[int, list["WaveAssignment"]] = {}
    for wa in all_wave_assignments:
        wave_id = wa.wave_id
        if wave_id not in wave_groups:
            wave_groups[wave_id] = []
        wave_groups[wave_id].append(wa)

    interval_s = interval_minutes * 60.0

    result: list[tuple[float, list["WaveAssignment"]]] = []
    for i, (wave_id, assignments) in enumerate(wave_groups.items()):
        release_time_s = sim_start_time_s + i * interval_s
        result.append((release_time_s, assignments))
        logger.debug(
            f"Wave {wave_id}: {len(assignments)} assignments "
            f"→ release at t={release_time_s:.1f}s"
        )

    logger.info(
        f"get_wave_batches_fixed: {len(result)} wave releases scheduled "
        f"(interval={interval_minutes} min, start={sim_start_time_s}s)"
    )
    return result


# ══════════════════════════════════════════════════════════════════════════════
# S14 — RQ4 Adaptive Wave-Release Strategies
# ══════════════════════════════════════════════════════════════════════════════

# ── RQ4 shift-level constants ──────────────────────────────────────────────────

SHIFT_DURATION_S    = 28_800    # 8 hours in seconds
N_PICKERS           = 5         # pickers available per shift (default)
STEADY_STATE_ORDERS = 200       # total orders in a steady-state shift
MORNING_PEAK_ORDERS = 200       # total orders in a morning-peak shift
FLASH_BURST_ORDERS  = 300       # total orders in a flash-burst stress test


# ── _SyntheticSession — write-suppressing session wrapper ─────────────────────

class _SyntheticSession:
    """
    Minimal session duck-type passed to run_wave_simulation() for synthetic runs.

    run_wave_simulation() bulk-inserts PickEvent and CongestionLog rows.
    Both tables carry FK constraints that synthetic IDs violate.
    This wrapper discards those inserts while allowing the SimPy simulation
    to run and return the 7-metric dict computed in-memory.

    See scripts/run_rq3_layout.py for full design rationale.
    """

    def execute(self, *args, **kwargs) -> None:
        """Discard PickEvent / CongestionLog INSERT statements."""
        pass

    def flush(self) -> None:
        """No-op — nothing was queued via this wrapper."""
        pass


# ── Demand profile generator ───────────────────────────────────────────────────

def generate_order_arrivals(
    profile_name: str,
    rng: random.Random,
) -> list[float]:
    """
    Generate sorted order arrival timestamps for one 8-hour shift.

    Parameters
    ----------
    profile_name : str
        One of "steady_state", "morning_peak", "flash_burst".
    rng : random.Random
        Seeded RNG instance for reproducibility.

    Returns
    -------
    list[float]
        Sorted list of arrival timestamps in [0, SHIFT_DURATION_S].
        Length guaranteed:
          steady_state  → STEADY_STATE_ORDERS (200)
          morning_peak  → MORNING_PEAK_ORDERS (200)
          flash_burst   → FLASH_BURST_ORDERS (300), all in [0, 900s]
        Minimum returned length: 1.

    Profile specifications
    ----------------------
    steady_state:
        Poisson process with rate = 200 / 28800 orders/second.
        200 inter-arrival times sampled from Exp(rate), cumsummed.
        Timestamps clipped to SHIFT_DURATION_S (no filtering — exactly
        STEADY_STATE_ORDERS arrivals are always returned).

    morning_peak:
        70% of orders (140) arrive uniformly in [0, 7200s].
        30% of orders (60) arrive uniformly in [7200s, 28800s].
        Total = MORNING_PEAK_ORDERS (200).

    flash_burst:
        300 orders arrive uniformly in [0, 900s] — first 15 minutes.
        No arrivals after 900s.
        Total = FLASH_BURST_ORDERS (300), stress test.
    """
    if profile_name == "steady_state":
        rate = STEADY_STATE_ORDERS / SHIFT_DURATION_S   # orders per second
        arrivals: list[float] = []
        t = 0.0
        for _ in range(STEADY_STATE_ORDERS):
            t += rng.expovariate(rate)
            arrivals.append(min(t, float(SHIFT_DURATION_S)))
        return sorted(arrivals)

    elif profile_name == "morning_peak":
        n_early = int(MORNING_PEAK_ORDERS * 0.70)   # 140
        n_late  = MORNING_PEAK_ORDERS - n_early      # 60
        early = [rng.uniform(0.0, 7200.0) for _ in range(n_early)]
        late  = [rng.uniform(7200.0, float(SHIFT_DURATION_S)) for _ in range(n_late)]
        return sorted(early + late)

    elif profile_name == "flash_burst":
        BURST_WINDOW_S = 900.0   # 15 minutes
        arrivals = [rng.uniform(0.0, BURST_WINDOW_S) for _ in range(FLASH_BURST_ORDERS)]
        return sorted(arrivals)

    else:
        raise ValueError(
            f"Unknown profile_name {profile_name!r}. "
            f"Expected one of: 'steady_state', 'morning_peak', 'flash_burst'."
        )


# ── Wave-release strategy functions ───────────────────────────────────────────

def release_fixed_10min(
    current_time_s: float,
    queue_size: int,
    active_picker_count: int,
    last_release_time_s: float,
    n_pickers_total: int = 5,
) -> bool:
    """Release if ≥10 minutes have elapsed since last release AND queue non-empty."""
    return (
        queue_size > 0
        and (current_time_s - last_release_time_s) >= 600.0
    )


def release_fixed_20min(
    current_time_s: float,
    queue_size: int,
    active_picker_count: int,
    last_release_time_s: float,
    n_pickers_total: int = 5,
) -> bool:
    """Release if ≥20 minutes have elapsed since last release AND queue non-empty."""
    return (
        queue_size > 0
        and (current_time_s - last_release_time_s) >= 1200.0
    )


def release_threshold_adaptive(
    current_time_s: float,
    queue_size: int,
    active_picker_count: int,
    last_release_time_s: float,
    n_pickers_total: int = 5,
) -> bool:
    """
    Release when queue depth >= TROLLEY_CAPACITY (27 orders).

    Rationale: one full trolley waiting → enough work for one picker tour.
    Also release if queue non-empty AND ≥15 minutes elapsed (safety valve).
    """
    QUEUE_THRESHOLD  = TROLLEY_CAPACITY   # = 27
    SAFETY_INTERVAL_S = 900.0            # 15 minutes
    elapsed = current_time_s - last_release_time_s
    return queue_size > 0 and (
        queue_size >= QUEUE_THRESHOLD
        or elapsed >= SAFETY_INTERVAL_S
    )


def release_dt_adaptive(
    current_time_s: float,
    queue_size: int,
    active_picker_count: int,
    last_release_time_s: float,
    n_pickers_total: int = 5,
) -> bool:
    """
    Digital-twin-informed release: considers queue depth, picker utilisation,
    and time since last release together.

    Three-gate rule:
      Gate 1 — minimum queue: queue_size >= MIN_QUEUE (= 5 orders)
               Prevents releasing nearly empty trolleys.
      Gate 2 — picker capacity: active_picker_count < n_pickers_total
               Prevents releasing when all pickers are already busy.
               This is the primary "digital twin" signal — real-time picker state.
      Gate 3 — minimum cooldown: elapsed >= 300s (5 min)
               Prevents back-to-back micro-releases. Once Gate 2 confirms
               capacity, releases happen at most every 5 minutes.

    Expected behaviour:
      - Steady-state: releases roughly every 5–10 min (capacity-gated)
      - Morning-peak: tight intervals early (capacity available), longer later
      - Flash-burst:  rapid successive releases to drain the burst queue fast
    """
    MIN_QUEUE = 5
    MIN_INTERVAL_S = 300.0   # 5-min cooldown between releases
    elapsed = current_time_s - last_release_time_s

    if queue_size < MIN_QUEUE:
        return False

    if active_picker_count >= n_pickers_total:
        return False   # all pickers busy — don't stack more work

    return elapsed >= MIN_INTERVAL_S


# ── Strategy registry ──────────────────────────────────────────────────────────

STRATEGIES: dict[str, Callable[[float, int, int, float, int], bool]] = {
    "fixed_10min":        release_fixed_10min,
    "fixed_20min":        release_fixed_20min,
    "threshold_adaptive": release_threshold_adaptive,
    "dt_adaptive":        release_dt_adaptive,
}


# ── Gini coefficient ───────────────────────────────────────────────────────────

def gini_coefficient(workloads: list[float]) -> float:
    """
    Gini coefficient of picker workloads (total items picked per picker).

    Range: [0, 1]  — 0 = perfect equality, 1 = maximum inequality.
    Uses the sorted-sum formula (O(n log n), numerically stable).
    Returns 0.0 for n <= 1 (single picker — no inequality possible).
    """
    n = len(workloads)
    if n <= 1 or sum(workloads) == 0:
        return 0.0
    xs = sorted(workloads)
    total = sum(xs)
    weighted = sum((i + 1) * x for i, x in enumerate(xs))  # 1-indexed
    return (2.0 * weighted) / (n * total) - (n + 1) / n


# ── Cliff's delta effect size ──────────────────────────────────────────────────

def cliffs_delta(x: list[float], y: list[float]) -> float:
    """
    Cliff's delta: P(x < y) − P(x > y).

    Range: [−1, 1]; interpretation:
      |d| < 0.147 — negligible
      |d| < 0.330 — small
      |d| < 0.474 — medium
      else         — large
    """
    n1, n2 = len(x), len(y)
    if n1 == 0 or n2 == 0:
        return 0.0
    gt = sum(1 for xi in x for yi in y if xi > yi)
    lt = sum(1 for xi in x for yi in y if xi < yi)
    return (gt - lt) / (n1 * n2)


# ── Shift-level simulator ──────────────────────────────────────────────────────

def run_shift_simulation(
    strategy_fn,
    arrivals: list[float],
    G: nx.Graph,
    layout: LayoutConfig,
    aisle_seg_map: dict[str, int],
    rng: random.Random,
    n_pickers: int = N_PICKERS,
    sim_run_id_base: int = 0,
) -> dict:
    """
    Simulate one full 8-hour shift under one wave-release strategy.

    Parameters
    ----------
    strategy_fn     : one of the four release_* functions
    arrivals        : sorted list of order arrival timestamps (seconds)
    G               : pre-built warehouse NetworkX graph
    layout          : LayoutConfig describing the warehouse
    aisle_seg_map   : {aisle_label: dummy_int_id} from make_synthetic_aisle_segment_map
    rng             : seeded random.Random instance
    n_pickers       : total pickers available for the shift (default: N_PICKERS=5)
    sim_run_id_base : base integer for synthetic wave IDs (avoids ID collisions)

    Returns
    -------
    dict with keys:
        gini_coefficient          : float — Gini of picker workloads [0, 1]
        session_completion_time_s : float — max(release + fulfillment) across waves
        mean_wave_fulfillment_s   : float — mean wave fulfillment time
        labor_utilization         : float — mean labor utilization across waves
        n_waves_released          : int   — total waves released in the shift
        throughput_lines_per_min  : float — total_picks / (completion_time / 60)
        total_picks               : int   — total orders processed

    Algorithm
    ---------
    Event-driven simulation:
    1. Walk arrival timeline; maintain queue of waiting orders.
    2. At each clock tick (next arrival OR next wave completion), check strategy.
    3. If strategy releases: dequeue up to WAVE_SIZE_CAP orders, run wave simulation.
    4. Track per-wave metrics and per-picker workload distribution.
    5. Aggregate shift-level metrics after all events.

    Simplification: waves are logically concurrent via active_pickers tracking,
    but each run_wave_simulation() call is synchronous. True SimPy concurrency
    is beyond RQ4 scope.
    """
    # ── State initialisation ──────────────────────────────────────────────────
    queue: list[int] = []                        # order tokens (integers)
    clock: float = 0.0
    last_release_time: float = 0.0              # treat shift start as t=0 baseline
    picker_workloads: dict[int, float] = {i: 0.0 for i in range(n_pickers)}
    picker_cursor: int = 0    # rolling counter — advances across waves so batches
                               # are distributed round-robin over all pickers
    active_pickers: int = 0
    wave_events: list[dict] = []
    wave_idx: int = 0
    pending_completions: list[tuple[float, int]] = []   # (completion_time, n_batches)
    arrival_ptr: int = 0

    total_locs: int = layout.n_aisles * layout.locs_per_aisle

    # ── Inner release helper ──────────────────────────────────────────────────

    def _do_release(current_clock: float) -> bool:
        """
        Dequeue orders, run wave simulation, record metrics.
        Returns True if a wave was released, False if queue empty.
        """
        nonlocal active_pickers, last_release_time, wave_idx, picker_cursor

        if not queue:
            return False

        # WAVE_SIZE_CAP: how many orders to dequeue this wave
        n_available = max(0, n_pickers - active_pickers)
        if n_available == 0:
            return False
        wave_size_cap = TROLLEY_CAPACITY * n_available
        dequeue_count = min(len(queue), wave_size_cap)

        # Dequeue
        dequeued = queue[:dequeue_count]
        del queue[:dequeue_count]

        # Cap n_picks at total available loc nodes
        n_picks = min(len(dequeued), total_locs)
        if n_picks == 0:
            return False

        # Generate synthetic wave
        was, plm, oim, _ = generate_synthetic_wave(
            layout, n_picks, rng, wave_id=wave_idx + 1
        )
        batches = form_fcfs_batches(was)

        if not batches:
            return False

        # Run wave simulation (synthetic session suppresses FK-violating inserts)
        metrics = run_wave_simulation(
            wave_id=wave_idx + 1,
            simulation_run_id=sim_run_id_base + wave_idx,
            session=_SyntheticSession(),
            G=G,
            batches=batches,
            pick_location_map=plm,
            aisle_segment_map=aisle_seg_map,
            operator_id_map=oim,
            routing_strategy="s_shape",
        )

        fulfillment_s = metrics["fulfillment_time_s"]
        n_batches_wave = len(batches)

        # Record wave event
        wave_events.append({
            "wave_idx":              wave_idx,
            "release_time_s":        current_clock,
            "fulfillment_time_s":    fulfillment_s,
            "n_picks":               n_picks,
            "n_batches":             n_batches_wave,
            "congestion_index":      metrics["congestion_index"],
            "labor_utilization":     metrics["labor_utilization"],
            "throughput_lines_per_min": metrics["throughput_lines_per_min"],
        })

        # Assign batch workloads round-robin across all waves using a rolling
        # picker_cursor so that picker 0 does not monopolise all shifts.
        for k, batch in enumerate(batches):
            picker_id = (picker_cursor + k) % n_pickers
            picker_workloads[picker_id] += float(batch.total_quantity)
        picker_cursor = (picker_cursor + len(batches)) % n_pickers

        # Track logical concurrency
        active_pickers += n_batches_wave
        completion_time = current_clock + fulfillment_s
        heapq.heappush(pending_completions, (completion_time, n_batches_wave))

        last_release_time = current_clock
        wave_idx += 1
        return True

    # ── Main event loop ───────────────────────────────────────────────────────

    while True:
        # Next timed event
        next_arrival = (
            arrivals[arrival_ptr] if arrival_ptr < len(arrivals) else float("inf")
        )
        next_completion = (
            pending_completions[0][0] if pending_completions else float("inf")
        )
        next_event = min(next_arrival, next_completion)

        if next_event == float("inf"):
            # No more timed events — drain remaining queue, advancing through
            # pending completions before each release so WAVE_SIZE_CAP stays full
            while queue:
                # Advance clock through all pending completions first
                while pending_completions:
                    comp_time, n_b = heapq.heappop(pending_completions)
                    clock = max(clock, comp_time)
                    active_pickers = max(0, active_pickers - n_b)
                if not _do_release(clock):
                    break
            break

        clock = next_event

        # Process wave completions at or before clock
        while pending_completions and pending_completions[0][0] <= clock:
            _, n_b = heapq.heappop(pending_completions)
            active_pickers = max(0, active_pickers - n_b)

        # Process order arrivals at or before clock
        while arrival_ptr < len(arrivals) and arrivals[arrival_ptr] <= clock:
            queue.append(arrival_ptr)
            arrival_ptr += 1

        # Try to release waves according to strategy
        while queue and strategy_fn(
            clock, len(queue), active_pickers, last_release_time, n_pickers
        ):
            if not _do_release(clock):
                break
            # Re-process any completions that happened at this same clock tick
            while pending_completions and pending_completions[0][0] <= clock:
                _, n_b = heapq.heappop(pending_completions)
                active_pickers = max(0, active_pickers - n_b)

    # ── Compute shift-level metrics ───────────────────────────────────────────

    if not wave_events:
        return {
            "gini_coefficient":          0.0,
            "session_completion_time_s": 0.0,
            "mean_wave_fulfillment_s":   0.0,
            "labor_utilization":         0.0,
            "n_waves_released":          0,
            "throughput_lines_per_min":  0.0,
            "total_picks":               0,
        }

    gini = gini_coefficient(list(picker_workloads.values()))

    session_completion = max(
        e["release_time_s"] + e["fulfillment_time_s"] for e in wave_events
    )
    mean_fulfillment = (
        sum(e["fulfillment_time_s"] for e in wave_events) / len(wave_events)
    )
    mean_labor = (
        sum(e["labor_utilization"] for e in wave_events) / len(wave_events)
    )
    n_waves = len(wave_events)
    total_picks = sum(e["n_picks"] for e in wave_events)
    throughput = (
        total_picks / (session_completion / 60.0)
        if session_completion > 0.0
        else 0.0
    )

    return {
        "gini_coefficient":          gini,
        "session_completion_time_s": session_completion,
        "mean_wave_fulfillment_s":   mean_fulfillment,
        "labor_utilization":         mean_labor,
        "n_waves_released":          n_waves,
        "throughput_lines_per_min":  throughput,
        "total_picks":               total_picks,
    }
