"""
DTWO SimPy Warehouse Simulation Environment
=============================================
Discrete-event simulation of the warehouse picking process.

Key design decisions:
- One SimPy Resource per AisleSegment (capacity=1 — narrow aisles)
- Picker processes request the aisle resource before entering
- If aisle is occupied: picker is blocked (was_blocked=True, waits)
- Travel time = shortest-path distance (cm) / WALK_SPEED_CM_S
- Pick time = BASE_PICK_TIME_S per item
- All events recorded to PickEvent table in DB

Simulation clock: seconds (matches timestamp_sim Float in CongestionLog)

6 primary metrics returned by run_wave_simulation():
  1. fulfillment_time_s       — max(picker_finish_times)
  2. total_travel_cm          — sum of all travel_distance_cm
  3. total_blocks             — count of was_blocked=True events
  4. congestion_index         — total_blocks / total_picks
  5. labor_utilization        — (total_picks × BASE_PICK_TIME_S)
                                / sum(picker_finish_times)   ∈ [0, 1]
  6. throughput_lines_per_min — total_picks / (fulfillment_time_s / 60)
  7. wave_balance_score       — 1 − std(finish_times) / mean(finish_times)
                                ∈ [0, 1]; edge case: 1.0 for ≤1 picker

Usage:
    metrics = run_wave_simulation(
        wave_id=123,
        simulation_run_id=1,
        session=session,
        G=warehouse_graph,
        batches=fcfs_batches,
        pick_location_map=...,
        aisle_segment_map=...,
        operator_id_map=...,
    )
"""
from __future__ import annotations

import logging
import math
import statistics
from typing import TYPE_CHECKING

import simpy

from agents.batching import Batch
from agents.routing import PickLocation, s_shape_route, largest_gap_route, inflate_graph_weights, DEPOT
from simulation.warehouse_graph import travel_time_s, WALK_SPEED_CM_S

if TYPE_CHECKING:
    import networkx as nx
    from sqlalchemy.orm import Session

logger = logging.getLogger("dtwo.simulation.env")

BASE_PICK_TIME_S = 6.0    # seconds per item pick action


def compute_wave_balance_score(finish_times: list[float]) -> float:
    """
    Compute wave balance score: 1 − (std / mean) of picker finish times.

    Range: [0, 1] — 1.0 means perfect balance (all pickers finish at once).
    Edge case: returns 1.0 if len(finish_times) <= 1 (no variance possible).
    """
    if len(finish_times) <= 1:
        return 1.0
    mean_t = statistics.mean(finish_times)
    if mean_t == 0.0:
        return 1.0
    std_t = statistics.stdev(finish_times)   # sample std (n-1 denominator)
    return max(0.0, 1.0 - (std_t / mean_t))


def run_wave_simulation(
    wave_id: int,
    simulation_run_id: int,
    session: "Session",
    G: "nx.Graph",
    batches: list[Batch],
    pick_location_map: dict[int, str],      # wa_id → original_location
    aisle_segment_map: dict[str, int],      # aisle_label → aisle_segment_id
    operator_id_map: dict[int, int],        # wa_id → operator_id
    routing_strategy: str = "s_shape",                        # NEW S09: "s_shape" | "largest_gap" | "congestion_aware"
    aisle_block_probs: "dict[str, float] | None" = None,      # NEW S09: required for "congestion_aware"
    edge_inflation_factor: float = 3.0,                       # NEW S09: inflation factor ∈ [1.0, 5.0]
) -> dict[str, float]:
    """
    Simulate one picking wave using SimPy.

    Parameters (S09 additions)
    --------------------------
    routing_strategy : str
        "s_shape"          — S-shape heuristic (default; unchanged behaviour)
        "largest_gap"      — Largest-gap heuristic (avoids traversing empty gap)
        "congestion_aware" — Inflate edge weights for high-probability aisles
                             before Dijkstra routing; uses aisle_block_probs.
    aisle_block_probs : dict[str, float] | None
        Required for routing_strategy="congestion_aware".
        Maps aisle_label → GBT blocking probability.  Derived from the
        aisle_features snapshot via predictor.predict_proba() per aisle.
    edge_inflation_factor : float
        Multiplier applied to flagged aisle edges (default 3.0).
        Valid range: [1.0, 5.0] per tech-stack.md hyperparameter grid.

    Returns dict of computed metrics (7 keys):
        fulfillment_time_s       : total wave duration in seconds
        total_travel_cm          : sum of all picker travel distances (cm)
        total_blocks             : number of blocking events
        congestion_index         : total_blocks / total_picks
        labor_utilization        : (total_picks × BASE_PICK_TIME_S)
                                   / sum(picker_finish_times)  ∈ [0, 1]
        throughput_lines_per_min : total_picks / (fulfillment_time_s / 60)
        wave_balance_score       : 1 − std(finish_times)/mean(finish_times)

    All PickEvent rows are written to DB within this function.
    CongestionLog rows are written at each aisle entry.

    Backward compatibility: all new parameters have defaults that reproduce
    the original s_shape behaviour so existing callers need no modification.
    """
    env = simpy.Environment()

    # ── S09: Prepare the routing graph ────────────────────
    # For "congestion_aware", inflate edge weights once before all picker
    # processes start.  All other strategies use G unchanged.
    if routing_strategy == "congestion_aware" and aisle_block_probs is not None:
        G_routing = inflate_graph_weights(
            G,
            aisle_block_probs,
            inflation_factor=edge_inflation_factor,
        )
        logger.debug(
            f"Congestion-aware routing: inflated graph for wave {wave_id} "
            f"(factor={edge_inflation_factor}, "
            f"flagged={sum(1 for p in aisle_block_probs.values() if p >= 0.5)} aisles)"
        )
    else:
        G_routing = G

    # ── Build aisle resources ──────────────────────────────
    # One Resource per aisle label (capacity=1 → narrow aisle)
    aisle_resources: dict[str, simpy.Resource] = {}
    for aisle_label in aisle_segment_map:
        aisle_resources[aisle_label] = simpy.Resource(env, capacity=1)

    # Collect results (appended by picker_process coroutines)
    pick_events_to_insert: list[dict]      = []
    congestion_logs_to_insert: list[dict]  = []
    picker_finish_times: list[float]       = []
    picker_stats: list[dict]               = []  # {finish_time, n_picks, pick_time_s}

    def picker_process(
        batch: Batch,
        batch_idx: int,
        operator_id: int,
    ):
        """SimPy generator: one picker executing one batch tour."""
        current_node = DEPOT
        picker_n_picks: int = 0   # count of picks completed by this picker

        # Build PickLocation list for S-shape routing
        pick_locs: list[PickLocation] = []
        wa_details: dict[str, int] = {}   # original_location → wa_id

        for wa_id in batch.wave_assignment_ids:
            loc_code = pick_location_map.get(wa_id)
            if loc_code is None or loc_code not in G.nodes:
                continue
            node_data = G.nodes[loc_code]
            pick_locs.append(
                PickLocation(
                    original_location=loc_code,
                    x_cm=node_data["x"],
                    y_cm=node_data["y"],
                )
            )
            wa_details[loc_code] = wa_id

        # ── S09: Dispatch routing strategy ───────────────────
        if routing_strategy == "largest_gap":
            route = largest_gap_route(pick_locs)
        else:
            # "s_shape" (default) and "congestion_aware"
            # Both use S-shape pick ordering; congestion_aware differs only
            # in the travel-time graph (G_routing has inflated aisle weights).
            route = s_shape_route(pick_locs)

        for loc_code in route:
            wa_id    = wa_details.get(loc_code)
            if wa_id is None:
                continue

            aisle_label = loc_code.rsplit("-", 1)[0]
            aisle_res   = aisle_resources.get(aisle_label)
            seg_id      = aisle_segment_map.get(aisle_label)

            # ── Travel to this pick location ─────────────────
            # congestion_aware uses G_routing (inflated weights for Dijkstra);
            # all other strategies use G unchanged.
            travel_secs = travel_time_s(G_routing, current_node, loc_code)

            if travel_secs == float("inf"):
                # Fallback: direct Euclidean estimate
                src  = G_routing.nodes.get(current_node, {})
                dest = G_routing.nodes.get(loc_code, {})
                if src and dest:
                    dist_cm = math.sqrt(
                        (dest.get("x", 0) - src.get("x", 0)) ** 2
                        + (dest.get("y", 0) - src.get("y", 0)) ** 2
                    )
                    travel_secs = dist_cm / WALK_SPEED_CM_S
                else:
                    travel_secs = 0.0

            travel_cm = travel_secs * WALK_SPEED_CM_S

            # ── Snapshot aisle occupancy before travel begins ────
            # Captured at the moment the picker departs for this location —
            # NOT at arrival.  This mirrors the production/demo use case where
            # the GBT predictor receives sensor readings at batching/dispatch
            # time (30–120 s before the picker reaches the aisle), breaking
            # the capacity=1 tautology (occupancy_at_arrival = int(was_blocked)).
            # users + queue = total pickers in or waiting for this aisle right now.
            pre_travel_occupancy: int = (
                len(aisle_res.users) + len(aisle_res.queue)
                if aisle_res is not None else 0
            )

            yield env.timeout(travel_secs)

            # ── Enter aisle (blocking check) ──────────────────
            was_blocked = False
            block_start = env.now

            if aisle_res is not None:
                req    = aisle_res.request()
                result = yield req | env.timeout(0)

                if req not in result:
                    # Aisle occupied — must wait for resource
                    was_blocked = True
                    yield req

                blocked_duration = env.now - block_start

                # Log congestion event
                if seg_id is not None:
                    # occupancy = pre-travel snapshot (users + queue at dispatch time).
                    # Recorded BEFORE travel so it is not tautological with was_blocked:
                    # the aisle state can change during the picker's transit (30–120 s).
                    # This matches production where the GBT reads from RFID/dashboard
                    # at wave-release time, not at the exact moment of aisle entry.
                    congestion_logs_to_insert.append({
                        "simulation_run_id":    simulation_run_id,
                        "aisle_segment_id":     seg_id,
                        "timestamp_sim":        float(env.now),
                        "occupancy":            pre_travel_occupancy,
                        "blocking_probability": None,   # GBT output — added in S06
                        "was_blocked":          was_blocked,
                    })

                # ── Perform pick ─────────────────────────────────
                yield env.timeout(BASE_PICK_TIME_S)
                aisle_res.release(req)
            else:
                # Aisle not in segment map (corridor or unmapped) — no blocking
                yield env.timeout(BASE_PICK_TIME_S)

            # Record PickEvent (no wall-clock timestamps in pure SimPy)
            pick_events_to_insert.append({
                "wave_assignment_id": wa_id,
                "operator_id":        operator_id,
                "travel_distance_cm": travel_cm,
                "was_blocked":        was_blocked,
            })
            picker_n_picks += 1

            current_node = loc_code

        # Travel back to depot after all picks in this tour
        return_secs = travel_time_s(G_routing, current_node, DEPOT)
        if return_secs == float("inf"):
            return_secs = 0.0
        return_cm = return_secs * WALK_SPEED_CM_S

        yield env.timeout(return_secs)
        finish_time = env.now
        picker_finish_times.append(finish_time)
        picker_stats.append({
            "finish_time":  finish_time,
            "n_picks":      picker_n_picks,
            "pick_time_s":  picker_n_picks * BASE_PICK_TIME_S,
        })

    # ── Launch one picker process per batch ───────────────────
    for batch_idx, batch in enumerate(batches):
        if not batch.wave_assignment_ids:
            continue
        wa_id_first = batch.wave_assignment_ids[0]
        op_id       = operator_id_map.get(wa_id_first, 1)
        env.process(picker_process(batch, batch_idx, op_id))

    # Run until all picker processes complete
    env.run()

    # ── Bulk-write PickEvents ─────────────────────────────────
    if pick_events_to_insert:
        from db.models import PickEvent
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        stmt = pg_insert(PickEvent.__table__).values(pick_events_to_insert)
        stmt = stmt.on_conflict_do_nothing()
        session.execute(stmt)

    # ── Bulk-write CongestionLogs ─────────────────────────────
    if congestion_logs_to_insert:
        from db.models import CongestionLog
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        stmt = pg_insert(CongestionLog.__table__).values(
            congestion_logs_to_insert
        )
        session.execute(stmt)

    session.flush()

    # ── Compute metrics ───────────────────────────────────────
    fulfillment_time_s = max(picker_finish_times) if picker_finish_times else 0.0

    total_travel_cm = sum(
        e.get("travel_distance_cm", 0.0) or 0.0
        for e in pick_events_to_insert
    )

    total_blocks = sum(
        1 for e in pick_events_to_insert if e.get("was_blocked", False)
    )

    total_pick_events = len(pick_events_to_insert)
    congestion_index  = (
        total_blocks / total_pick_events if total_pick_events > 0 else 0.0
    )

    # ── Metric 5: labor_utilization ───────────────────────────
    # = (total_picks × BASE_PICK_TIME_S) / sum(picker_finish_times)
    # Fraction of picker time spent on productive picking [0, 1]
    total_productive_s = total_pick_events * BASE_PICK_TIME_S
    sum_finish_times   = sum(picker_finish_times)
    labor_utilization  = (
        total_productive_s / sum_finish_times
        if sum_finish_times > 0.0
        else 0.0
    )
    # Clamp to [0, 1] (should be within range but guard against float edge cases)
    labor_utilization = min(1.0, max(0.0, labor_utilization))

    # ── Metric 6: throughput_lines_per_min ───────────────────
    # = total_picks / (fulfillment_time_s / 60)   [lines / minute]
    throughput_lines_per_min = (
        total_pick_events / (fulfillment_time_s / 60.0)
        if fulfillment_time_s > 0.0
        else 0.0
    )

    # ── Metric 7: wave_balance_score ─────────────────────────
    # = 1 − std(picker_finish_times) / mean(picker_finish_times)  ∈ [0, 1]
    wave_balance_score = compute_wave_balance_score(picker_finish_times)

    logger.info(
        f"Wave simulation complete: "
        f"fulfillment={fulfillment_time_s:.1f}s "
        f"travel={total_travel_cm:.0f}cm "
        f"blocks={total_blocks}/{total_pick_events} "
        f"labor={labor_utilization:.3f} "
        f"throughput={throughput_lines_per_min:.2f}lpm "
        f"balance={wave_balance_score:.3f}"
    )

    return {
        "fulfillment_time_s":       fulfillment_time_s,
        "total_travel_cm":          total_travel_cm,
        "total_blocks":             total_blocks,
        "congestion_index":         congestion_index,
        "labor_utilization":        labor_utilization,
        "throughput_lines_per_min": throughput_lines_per_min,
        "wave_balance_score":       wave_balance_score,
    }
