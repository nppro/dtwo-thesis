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
import random
import statistics
from typing import TYPE_CHECKING

import simpy

from agents.batching import Batch
from agents.routing import (
    DEPOT,
    PickLocation,
    compute_live_block_probs,
    inflate_graph_weights,
    largest_gap_route,
    plan_route_to,
    s_shape_route,
)
from simulation.warehouse_graph import travel_time_s, WALK_SPEED_CM_S

if TYPE_CHECKING:
    import networkx as nx
    from sqlalchemy.orm import Session
    from agents.predictor import CongestionPredictor

logger = logging.getLogger("dtwo.simulation.env")

BASE_PICK_TIME_S  = 6.0   # mean seconds per item pick action
PICK_TIME_STD_S   = 1.5   # std dev — CV ≈ 25%, consistent with warehouse ops literature
PICK_TIME_MIN_S   = 1.0   # hard floor: no pick faster than 1 s
PICK_TIME_MAX_S   = 30.0  # hard ceiling: pathological outlier guard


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
    pick_location_map: dict[int, str],               # wa_id → original_location
    aisle_segment_map: dict[str, int],               # aisle_label → aisle_segment_id
    operator_id_map: dict[int, int],                 # wa_id → operator_id
    routing_strategy: str = "s_shape",               # "s_shape" | "largest_gap" | "congestion_aware"
    # S12: Dynamic re-routing parameters
    estimated_wait_time_s: float = 3.0,              # expected blocking delay (tunable hyperparameter)
    predictor: "CongestionPredictor | None" = None,  # GBT predictor for live probability estimates
    static_feature_dicts: "dict[str, dict[str, float]] | None" = None,  # AisleFeatures.to_dict() per aisle
    aisle_geometry: "dict[str, tuple[float, float]] | None" = None,      # aisle_label → (x_mid_cm, aisle_width_cm)
) -> dict[str, float]:
    """
    Simulate one picking wave using SimPy.

    Parameters (S09 additions)
    --------------------------
    routing_strategy : str
        "s_shape"          — S-shape heuristic (default; unchanged behaviour)
        "largest_gap"      — Largest-gap heuristic (avoids traversing empty gap)
        "congestion_aware" — Inflate edge weights via additive penalty formula
                             before Dijkstra routing; uses aisle_block_probs.
    aisle_block_probs : dict[str, float] | None
        Required for routing_strategy="congestion_aware".
        Maps aisle_label → GBT blocking probability in [0, 1].
        Derived from predictor.predict_proba(aisle_features) per aisle.
    congestion_penalty_weight : float
        Condition gate for the routing layer (S11 fix).
        0.0 → sequential baseline (no edge inflation regardless of routing_strategy).
        >0.0 → DTWO joint (e.g., 1.5); scales the additive penalty term:
            new_weight = base_dist + prob × congestion_penalty_weight × inflation_factor
        Passed directly to inflate_graph_weights().
    edge_inflation_factor : float
        cm-scale multiplier in the additive penalty formula (default 5.0).
        Calibrate to represent expected blocking delay in centimetres.
        See inflate_graph_weights() docstring for physical calibration guidance.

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

    # ── S12: Dynamic routing — no static G_routing pre-computation ───────────
    # Under "congestion_aware" routing, each picker now re-queries the GBT
    # predictor at every routing decision point (once per pick item) using
    # the live SimPy state (current time + current aisle occupancies).
    # G_routing is computed fresh inside picker_process; the base graph G is
    # passed through and never mutated.
    #
    # For "s_shape" and "largest_gap", G is used directly (G_routing = G)
    # and plan_route_to(G, G, ...) measures actual physical distance correctly.
    #
    # Condition separation: routing_strategy drives which code path executes —
    # no gate flag needed.  predictor=None is a safe fallback that degrades to
    # s_shape routing if the condition is misconfigured.

    # ── Build aisle resources ──────────────────────────────
    # One Resource per aisle label (capacity=1 → narrow aisle)
    aisle_resources: dict[str, simpy.Resource] = {}
    for aisle_label in aisle_segment_map:
        aisle_resources[aisle_label] = simpy.Resource(env, capacity=1)

    # Collect results (appended by picker_process coroutines)
    pick_events_to_insert: list[dict]      = []
    congestion_logs_to_insert: list[dict]  = []
    picker_routes_to_insert: list[dict]    = []   # PickerRoute rows for 3D route replay
    picker_finish_times: list[float]       = []
    picker_stats: list[dict]               = []  # {finish_time, n_picks, pick_time_s}

    # Per-picker waypoint counter — shared via closure (mutable dict)
    _route_order: dict[int, int] = {}   # operator_id → next waypoint_order

    def _next_order(op_id: int) -> int:
        """Return the next waypoint_order for this operator and increment."""
        _route_order[op_id] = _route_order.get(op_id, 0) + 1
        return _route_order[op_id]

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

        # ── S09: Dispatch pick ordering strategy ─────────────
        # Ordering is always computed upfront (s_shape or largest_gap).
        # For congestion_aware, the TRAVEL GRAPH is refreshed dynamically at
        # each pick step — the ordering here is just the sequence of destinations.
        if routing_strategy == "largest_gap":
            route = largest_gap_route(pick_locs)
        else:
            route = s_shape_route(pick_locs)

        for loc_code in route:
            wa_id    = wa_details.get(loc_code)
            if wa_id is None:
                continue

            aisle_label = loc_code.rsplit("-", 1)[0]
            aisle_res   = aisle_resources.get(aisle_label)
            seg_id      = aisle_segment_map.get(aisle_label)

            # ── S12: Dynamic re-routing at each pick step ─────────────────────
            # For congestion_aware: re-query the GBT predictor with the
            # CURRENT simulation state (env.now, live aisle occupancies) and
            # inflate the graph accordingly.  Because random.seed differs per
            # replication, pickers are in different aisle states at each env.now,
            # producing different live_probs → different G_routing → non-zero
            # variance in travel_distance_cm across 50 replications.
            #
            # For s_shape / largest_gap: G_routing = G (no inflation).
            # plan_route_to(G, G, ...) always measures on the base graph, which
            # also fixes the travel-distance over-reporting from S11 (where
            # travel_cm = travel_secs_on_inflated × WALK_SPEED logged phantom
            # congestion-penalty distances as real travel).
            if (
                routing_strategy == "congestion_aware"
                and predictor is not None
                and static_feature_dicts
            ):
                live_probs = compute_live_block_probs(
                    current_time_s=float(env.now),
                    aisle_resources=aisle_resources,
                    static_feature_dicts=static_feature_dicts,
                    predictor=predictor,
                    aisle_geometry=aisle_geometry,
                )
                G_routing = inflate_graph_weights(
                    G,
                    live_probs,
                    estimated_wait_time_s=estimated_wait_time_s,
                )
            else:
                G_routing = G  # s_shape / largest_gap: unmodified base graph

            # plan_route_to: route decision on G_routing, distance measured on G
            travel_cm, travel_secs = plan_route_to(G, G_routing, current_node, loc_code)

            # ── Stage 1: Pre-entry feature snapshot at DEPARTURE time ────────────
            # Captured at T=env.now — the moment this picker dispatches toward
            # this aisle, BEFORE travel begins.
            #
            # Design rationale (anti-leakage):
            #   The S11 resource-before-travel ordering created target leakage:
            #   with capacity=1, measuring occupancy at T=0 then requesting the
            #   resource in the SAME SimPy tick made was_blocked fully
            #   deterministic from occupancy (occupancy ≥ 1 ↔ blocked=True),
            #   yielding SHAP(occupancy)=5.707 and F1=1.000.
            #
            #   The correct design introduces a temporal gap:
            #     snapshot  →  transit (30–150 s)  →  request  →  label
            #   During transit, other pickers independently enter and leave the
            #   target aisle.  The state at arrival is CORRELATED with but NOT
            #   DETERMINISTIC of occupancy_before_entry, forcing the GBT to learn
            #   a genuine probabilistic mapping across all 7 features.
            #
            # `occupancy_before_entry` = len(users) + len(queue) measured BEFORE
            # this picker calls request() — self-counting is structurally
            # impossible here.  This matches the production deployment contract:
            # the GBT predictor reads RFID/dashboard state at dispatch time,
            # ~30–150 s before the picker physically enters the aisle.
            pre_entry_timestamp: float = float(env.now)
            occupancy_before_entry: int = (
                len(aisle_res.users) + len(aisle_res.queue)
                if aisle_res is not None else 0
            )

            # ── Route event: DEPART (record departure from current position) ────
            # Capture x,y of the current node (corridor waypoint or DEPOT).
            # z_cm = 0 (ground floor — picker is in the corridor at this point).
            if simulation_run_id is not None:
                dep_node_data = G.nodes.get(current_node, {})
                picker_routes_to_insert.append({
                    "simulation_run_id": simulation_run_id,
                    "operator_id":       operator_id,
                    "waypoint_order":    _next_order(operator_id),
                    "x_cm":              float(dep_node_data.get("x_cm", dep_node_data.get("x", 0.0))),
                    "y_cm":              float(dep_node_data.get("y_cm", dep_node_data.get("y", 0.0))),
                    "z_cm":              0.0,
                    "sim_time_s":        float(env.now),
                    "event_type":        "depart",
                })

            # ── Stage 2: Transit (aisle state evolves freely) ────────────────────
            # No resource held during travel.  Concurrent pickers enter and
            # leave the target aisle independently over these travel_secs.
            # The aisle state at arrival is NOT determined by occupancy_before_entry.
            yield env.timeout(travel_secs)

            # ── Stage 3: Aisle entry — attempt resource acquisition ───────────────
            # was_blocked is resolved HERE (at arrival), not at dispatch time.
            # The temporal gap between snapshot (Stage 1) and label (Stage 3) is
            # the gap that eliminates target leakage.
            was_blocked = False
            block_start = env.now

            if aisle_res is not None:
                req    = aisle_res.request()
                result = yield req | env.timeout(0)

                if req not in result:
                    # Aisle still occupied on arrival — wait at corridor entrance.
                    # Route event: BLOCKED (picker waits outside aisle face)
                    was_blocked = True
                    if simulation_run_id is not None:
                        arr_node_data = G.nodes.get(loc_code, {})
                        picker_routes_to_insert.append({
                            "simulation_run_id": simulation_run_id,
                            "operator_id":       operator_id,
                            "waypoint_order":    _next_order(operator_id),
                            "x_cm":              float(arr_node_data.get("x_cm", arr_node_data.get("x", 0.0))),
                            "y_cm":              float(arr_node_data.get("y_cm", arr_node_data.get("y", 0.0))),
                            "z_cm":              0.0,   # waiting at ground level in corridor
                            "sim_time_s":        float(env.now),
                            "event_type":        "blocked",
                        })
                    yield req
                    # Route event: RESUME (aisle cleared, picker enters)
                    if simulation_run_id is not None:
                        arr_node_data = G.nodes.get(loc_code, {})
                        picker_routes_to_insert.append({
                            "simulation_run_id": simulation_run_id,
                            "operator_id":       operator_id,
                            "waypoint_order":    _next_order(operator_id),
                            "x_cm":              float(arr_node_data.get("x_cm", arr_node_data.get("x", 0.0))),
                            "y_cm":              float(arr_node_data.get("y_cm", arr_node_data.get("y", 0.0))),
                            "z_cm":              0.0,
                            "sim_time_s":        float(env.now),
                            "event_type":        "resume",
                        })

                blocked_duration: float = env.now - block_start

                # ── Stage 4: Delayed log commit ───────────────────────────────────
                # The complete CongestionLog record is assembled only now:
                #   • Features (timestamp, occupancy): captured at dispatch (Stage 1)
                #   • Label (was_blocked):             resolved at arrival (Stage 3)
                # This is the correct non-leaky training signal for the GBT:
                #   X = warehouse state at dispatch → y = blocking outcome at arrival
                if seg_id is not None:
                    congestion_logs_to_insert.append({
                        "simulation_run_id":    simulation_run_id,
                        "aisle_segment_id":     seg_id,
                        "timestamp_sim":        pre_entry_timestamp,     # dispatch time
                        "occupancy":            occupancy_before_entry,  # pre-entry count
                        "blocking_probability": None,
                        "was_blocked":          was_blocked,             # arrival outcome
                    })

                # Route event: ARRIVE at storage location face
                # z_cm = z_level × 100 (shelf height in cm); z_level from loc_code suffix
                if simulation_run_id is not None:
                    arr_node_data = G.nodes.get(loc_code, {})
                    # Extract z_level from node data (stored as z_cm = shelf level 1–4)
                    raw_z = float(arr_node_data.get("z_cm", arr_node_data.get("z", 1.0)))
                    z_height = raw_z * 100.0 if raw_z <= 4 else raw_z  # normalise level→cm
                    picker_routes_to_insert.append({
                        "simulation_run_id": simulation_run_id,
                        "operator_id":       operator_id,
                        "waypoint_order":    _next_order(operator_id),
                        "x_cm":              float(arr_node_data.get("x_cm", arr_node_data.get("x", 0.0))),
                        "y_cm":              float(arr_node_data.get("y_cm", arr_node_data.get("y", 0.0))),
                        "z_cm":              z_height,
                        "sim_time_s":        float(env.now),
                        "event_type":        "arrive",
                    })

                # Perform pick while holding the aisle resource.
                # Pick time is drawn from a truncated Gaussian each call so
                # that different replication seeds (set by the caller via
                # random.seed(seed) in replication_runner.py) produce
                # genuinely different simulation trajectories — enabling
                # meaningful std estimates and valid Wilcoxon testing across
                # 50 replications.  Mean = BASE_PICK_TIME_S, CV ≈ 25%.
                pick_time_s = min(
                    PICK_TIME_MAX_S,
                    max(PICK_TIME_MIN_S, random.gauss(BASE_PICK_TIME_S, PICK_TIME_STD_S)),
                )
                yield env.timeout(pick_time_s)

                # Route event: PICK (item retrieved from shelf)
                if simulation_run_id is not None:
                    arr_node_data = G.nodes.get(loc_code, {})
                    raw_z = float(arr_node_data.get("z_cm", arr_node_data.get("z", 1.0)))
                    z_height = raw_z * 100.0 if raw_z <= 4 else raw_z
                    picker_routes_to_insert.append({
                        "simulation_run_id": simulation_run_id,
                        "operator_id":       operator_id,
                        "waypoint_order":    _next_order(operator_id),
                        "x_cm":              float(arr_node_data.get("x_cm", arr_node_data.get("x", 0.0))),
                        "y_cm":              float(arr_node_data.get("y_cm", arr_node_data.get("y", 0.0))),
                        "z_cm":              z_height,
                        "sim_time_s":        float(env.now),
                        "event_type":        "pick",
                    })

                aisle_res.release(req)
            else:
                # Aisle not in segment map (corridor / unmapped) — free passage
                pick_time_s = min(
                    PICK_TIME_MAX_S,
                    max(PICK_TIME_MIN_S, random.gauss(BASE_PICK_TIME_S, PICK_TIME_STD_S)),
                )
                yield env.timeout(pick_time_s)

            # Record PickEvent (no wall-clock timestamps in pure SimPy)
            pick_events_to_insert.append({
                "wave_assignment_id": wa_id,
                "operator_id":        operator_id,
                "travel_distance_cm": travel_cm,
                "was_blocked":        was_blocked,
            })
            picker_n_picks += 1

            current_node = loc_code

        # ── Return to depot — one final dynamic routing decision ─────────────
        if (
            routing_strategy == "congestion_aware"
            and predictor is not None
            and static_feature_dicts
        ):
            live_probs_final = compute_live_block_probs(
                current_time_s=float(env.now),
                aisle_resources=aisle_resources,
                static_feature_dicts=static_feature_dicts,
                predictor=predictor,
                aisle_geometry=aisle_geometry,
            )
            G_routing_final = inflate_graph_weights(
                G,
                live_probs_final,
                estimated_wait_time_s=estimated_wait_time_s,
            )
        else:
            G_routing_final = G

        return_cm, return_secs = plan_route_to(G, G_routing_final, current_node, DEPOT)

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

    # ── Bulk-write PickerRoutes (3D route replay) ─────────────
    if picker_routes_to_insert:
        from db.models import PickerRoute
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        stmt = pg_insert(PickerRoute.__table__).values(picker_routes_to_insert)
        stmt = stmt.on_conflict_do_nothing()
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
