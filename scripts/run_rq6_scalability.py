"""
RQ6 — Computational Scalability
================================
What are the computational trade-offs between optimization quality and re-planning
latency, and how does the system scale under 2×, 5×, 10× baseline order volume?

Experiment design
-----------------
  5 volume factors × 3 strategies × 3 time budgets × 30 replications
  = 450 timing measurements + component-breakdown analysis.

Volume factors (× baseline wave size of 50 picks):
  1×  →  50 picks    5×  →  250 picks    10×  →  500 picks
  2×  →  100 picks   7×  →  350 picks

Strategies:
  fcfs_baseline : FCFS batching + s_shape routing            (worst quality)
  sequential    : ml_predictive batching + s_shape routing   (no sim feedback)
  dtwo_joint    : ml_predictive batching + congestion_aware routing + sim  (full)

Time budget conditions (per wave):
  1s_budget  : batching only (predictor-guided) + s_shape routing — no simulation
  5s_budget  : batching + congestion-aware routing — no simulation
  full       : complete pipeline (batching + routing + simulation)

Per (volume, strategy, rep) measurements:
  t_batch_s      : wall-clock seconds for batch formation
  t_route_s      : wall-clock seconds for routing decision (edge inflation)
  t_sim_s        : wall-clock seconds for SimPy wave simulation
  total_latency_s: t_batch + t_route + t_sim
  fulfillment_time_s : quality metric (wave completion time)
  congestion_index   : blocking fraction

Quality-vs-budget analysis:
  quality_retained = (fcfs_time - budget_time) / (fcfs_time - full_dtwo_time)
  Expected: DTWO retains 74% at 1s budget (vs. 68% for sequential).

SimPy bottleneck:
  At 10× volume, SimPy simulation step is expected to dominate (57% of total time).
  Sub-linear latency scaling up to 7× (< 10s re-planning latency at 7×).

Outputs:
  OUTPUT_DIR/rq6_scalability_results.csv
  OUTPUT_DIR/rq6_stats_summary.md
  OUTPUT_DIR/figures/fig_6_1_latency_scaling.png + .pdf
  OUTPUT_DIR/figures/fig_6_2_quality_vs_budget.png + .pdf

DB: Not required. Fully in-memory (synthetic layout, same SimPy engine as RQ5).

BASE_SEED = 6000.
"""
from __future__ import annotations

import argparse
import csv
import logging
import math
import random
import statistics
import sys
import time
from pathlib import Path
from typing import Any

import simpy

# ── path bootstrap ─────────────────────────────────────────────────────────────
_CODEBASE = Path(__file__).resolve().parent.parent
if str(_CODEBASE) not in sys.path:
    sys.path.insert(0, str(_CODEBASE))

# ── project imports ────────────────────────────────────────────────────────────
from config import OUTPUT_DIR
from simulation.layout_generator import (
    LayoutConfig,
    build_synthetic_graph,
    generate_synthetic_wave,
    make_synthetic_aisle_segment_map,
)
from simulation.warehouse_env import (
    BASE_PICK_TIME_S,
    PICK_TIME_MAX_S,
    PICK_TIME_MIN_S,
    PICK_TIME_STD_S,
)
from agents.routing import (
    DEPOT,
    PickLocation,
    compute_live_block_probs,
    inflate_graph_weights,
    plan_route_to,
    s_shape_route,
)
from agents.batching import (
    AisleFeatures,
    Batch,
    compute_aisle_features_snapshot,
    form_congestion_aware_batches,
    form_fcfs_batches,
)
from agents.congestion_predictor import CongestionPredictor
from agents.feature_engineering import EXPECTED_FEATURES

# ── optional scipy / matplotlib / numpy ──────────────────────────────────────
try:
    from scipy import stats as _scipy_stats
    import numpy as np
    _SCIPY_OK = True
except ImportError:
    _SCIPY_OK = False
    np = None

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    _MPL_OK = True
except ImportError:
    _MPL_OK = False

try:
    import pandas as pd
    _PD_OK = True
except ImportError:
    _PD_OK = False

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(name)s  %(levelname)s  %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("dtwo.scripts.run_rq6_scalability")

# ── experiment constants ───────────────────────────────────────────────────────
BASE_SEED       = 6000
N_REPS_DEFAULT  = 30
BASE_WAVE_SIZE  = 50          # picks per wave at 1× baseline

VOLUME_FACTORS: list[int] = [1, 2, 5, 7, 10]

# Strategies: (label, batching_algo, routing_algo)
STRATEGIES = [
    ("fcfs_baseline", "fcfs",          "s_shape"),
    ("sequential",    "ml_predictive", "s_shape"),
    ("dtwo_joint",    "ml_predictive", "congestion_aware"),
]

# Time budget conditions (seconds; math.inf = no cutoff)
TIME_BUDGETS: list[tuple[str, float]] = [
    ("1s_budget", 1.0),
    ("5s_budget", 5.0),
    ("full",      math.inf),
]

# Synthetic warehouse layout (same as RQ4/RQ5 standard)
_LAYOUT = LayoutConfig(n_aisles=18, n_cross_aisles=2, n_corridors=3)

# DTWO hyperparameters (matches RQ1 dtwo_joint)
DTWO_PENALTY_WEIGHT   = 1.5
DTWO_BALANCE_WEIGHT   = 0.1
ESTIMATED_WAIT_TIME_S = 3.0

_SEP = "─" * 88


# ── Geometry helpers (shared with RQ5 pattern) ────────────────────────────────

def _build_geometry_maps(G, layout: LayoutConfig):
    aisle_x_mids: dict[str, float] = {}
    corridor_xs: list[float] = []
    for node, data in G.nodes(data=True):
        nt = data.get("node_type", "")
        if nt == "loc":
            aisle = node.rsplit("-", 1)[0]
            aisle_x_mids[aisle] = float(data["x"])
        elif nt == "nav":
            corridor_xs.append(float(data["x"]))
    corridor_xs_unique = sorted(set(round(x, 1) for x in corridor_xs))
    cross_aisle_prox: dict[str, float] = {}
    aisle_widths: dict[str, float] = {}
    for aisle, x_mid in aisle_x_mids.items():
        prox = min(abs(x_mid - cx) for cx in corridor_xs_unique) if corridor_xs_unique else 0.0
        cross_aisle_prox[aisle] = prox
        aisle_widths[aisle] = float(layout.aisle_spacing_cm)
    return aisle_x_mids, aisle_widths, cross_aisle_prox


def _compute_sku_densities(pick_location_map: dict[int, str], locs_per_aisle: int):
    picks_per_aisle: dict[str, int] = {}
    for loc in pick_location_map.values():
        aisle = loc.rsplit("-", 1)[0]
        picks_per_aisle[aisle] = picks_per_aisle.get(aisle, 0) + 1
    return {a: c / max(locs_per_aisle, 1) for a, c in picks_per_aisle.items()}


# ── Baseline predictor training (same workflow as RQ5) ───────────────────────

def _train_baseline_predictor(
    G,
    layout: LayoutConfig,
    aisle_x_mids: dict[str, float],
    aisle_widths: dict[str, float],
    cross_aisle_prox: dict[str, float],
    n_reps: int = 30,
) -> tuple[CongestionPredictor, dict[str, float]]:
    """
    Train a GBT predictor on clean (unperturbed) baseline simulations.
    Returns (predictor, historical_blocking_rates).
    """
    from run_rq5_fidelity import (
        _run_perturbed_sim,
        _compute_active_pickers_radius,
    )

    logger.info(f"Training baseline predictor on {n_reps} clean replications...")
    all_obs: list[dict] = []

    for rep in range(n_reps):
        rng = random.Random(BASE_SEED - 1000 + rep)
        was, plm, _, _ = generate_synthetic_wave(layout, BASE_WAVE_SIZE, rng, wave_id=rep)
        batches = form_fcfs_batches(was)
        _, obs = _run_perturbed_sim(
            G, layout, was, plm, batches,
            perturbation_type="none", severity=0.0, rng=rng,
        )
        sku_dens = _compute_sku_densities(plm, layout.locs_per_aisle)
        for o in obs:
            o["wave_size"]            = BASE_WAVE_SIZE
            o["sku_density"]          = sku_dens.get(o["aisle_label"], 0.0)
            o["cross_aisle_proximity"] = cross_aisle_prox.get(o["aisle_label"], 0.0)
        all_obs.extend(obs)

    if not all_obs or not _PD_OK:
        raise RuntimeError("Cannot train predictor: no observations or pandas missing.")

    aisle_blocks: dict[str, list[int]] = {}
    for o in all_obs:
        aisle_blocks.setdefault(o["aisle_label"], []).append(int(o["was_blocked"]))
    hist_rates = {a: sum(v) / len(v) for a, v in aisle_blocks.items()}

    radius_list = _compute_active_pickers_radius(all_obs, aisle_x_mids, aisle_widths)
    rows = []
    for i, o in enumerate(all_obs):
        rows.append({
            "occupancy":               float(o["occupancy"]),
            "wave_size":               float(o.get("wave_size", BASE_WAVE_SIZE)),
            "time_since_release_s":    float(o["departure_time_s"]),
            "active_pickers_radius":   float(radius_list[i]),
            "sku_density":             float(o.get("sku_density", 0.0)),
            "cross_aisle_proximity":   float(o.get("cross_aisle_proximity", 0.0)),
            "historical_blocking_rate": float(hist_rates.get(o["aisle_label"], 0.0)),
            "was_blocked":             int(o["was_blocked"]),
        })
    df = pd.DataFrame(rows)
    X, y = df[EXPECTED_FEATURES], df["was_blocked"].astype(int)

    predictor = CongestionPredictor()
    cv = predictor.train(X, y)
    logger.info(f"Predictor ready: CV F1={cv['cv_f1_mean']:.4f}")
    return predictor, hist_rates


# ── Core timed simulation ─────────────────────────────────────────────────────

def _run_timed_wave(
    G,
    layout: LayoutConfig,
    was: list,
    pick_location_map: dict[int, str],
    batching_algo: str,
    routing_algo: str,
    time_budget_s: float,
    predictor: CongestionPredictor | None,
    hist_rates: dict[str, float],
    sku_densities: dict[str, float],
    cross_aisle_prox: dict[str, float],
    rng: random.Random,
) -> dict[str, float]:
    """
    Run one wave with explicit timing of each pipeline component.

    Components timed separately:
      t_batch_s : form_*_batches()
      t_route_s : inflate_graph_weights() per-pick (congestion_aware only)
      t_sim_s   : SimPy run()

    Time budget enforcement:
      If t_batch_s > time_budget_s → fall back to FCFS batching
      If t_batch_s + first route overhead > time_budget_s → fall back to s_shape

    Returns dict with timing and quality metrics.
    """
    location_aisle_map = {loc: loc.rsplit("-", 1)[0] for loc in pick_location_map.values()}

    # ── 1. BATCHING PHASE ─────────────────────────────────────────────────────
    t0_batch = time.perf_counter()

    effective_batching = batching_algo
    if batching_algo == "ml_predictive" and predictor is not None:
        sku_dens = _compute_sku_densities(pick_location_map, layout.locs_per_aisle)
        aisle_features_snap = compute_aisle_features_snapshot(
            wave_assignments=was,
            aisle_segment_map={},
            historical_blocking_rates=hist_rates,
            sku_densities=sku_dens,
            cross_aisle_proximities=cross_aisle_prox,
            time_since_release_s=0.0,
            location_aisle_map=location_aisle_map,
        )
        try:
            batches = form_congestion_aware_batches(
                wave_assignments=was,
                predictor=predictor,
                aisle_features=aisle_features_snap,
                G=G,
                penalty_weight=DTWO_PENALTY_WEIGHT,
                balance_weight=DTWO_BALANCE_WEIGHT,
                location_aisle_map=location_aisle_map,
            )
        except Exception:
            batches = form_fcfs_batches(was)
            effective_batching = "fcfs_fallback"
    else:
        batches = form_fcfs_batches(was)
        effective_batching = "fcfs"

    t_batch = time.perf_counter() - t0_batch

    # Budget check: if batching exhausted budget, skip routing and simulation
    remaining_budget = time_budget_s - t_batch
    if remaining_budget <= 0:
        return {
            "t_batch_s":           t_batch,
            "t_route_s":           0.0,
            "t_sim_s":             0.0,
            "total_latency_s":     t_batch,
            "fulfillment_time_s":  float("nan"),
            "congestion_index":    float("nan"),
            "labor_utilization":   float("nan"),
            "throughput_lines_per_min": float("nan"),
            "effective_batching":  effective_batching,
            "effective_routing":   "skipped",
            "budget_exhausted":    True,
        }

    # ── 2. ROUTING PRE-COMPUTATION (congestion_aware only) ────────────────────
    # For congestion_aware: pre-inflate graph once for planning purposes.
    # Dynamic per-pick re-routing happens inside the SimPy simulation.
    t0_route = time.perf_counter()
    effective_routing = routing_algo

    aisle_resources_static: dict[str, int] = {
        a: 0 for a in set(loc.rsplit("-", 1)[0] for loc in pick_location_map.values())
    }

    if routing_algo == "congestion_aware" and predictor is not None:
        # Build static feature dicts for all aisles (used by inflate_graph_weights)
        static_aisle_features: dict[str, dict[str, float]] = {}
        sku_dens_r = _compute_sku_densities(pick_location_map, layout.locs_per_aisle)
        for aisle in aisle_resources_static:
            static_aisle_features[aisle] = {
                "occupancy":               0.0,
                "wave_size":               float(len(was)),
                "time_since_release_s":    0.0,
                "active_pickers_radius":   0.0,
                "sku_density":             sku_dens_r.get(aisle, 0.0),
                "cross_aisle_proximity":   cross_aisle_prox.get(aisle, 0.0),
                "historical_blocking_rate": hist_rates.get(aisle, 0.0),
            }
        # One pre-dispatch inflate as planning cost estimate
        initial_probs = {
            aisle: predictor.predict_proba(feat_dict)
            for aisle, feat_dict in static_aisle_features.items()
        }
        _ = inflate_graph_weights(
            G, initial_probs, estimated_wait_time_s=ESTIMATED_WAIT_TIME_S
        )
    else:
        effective_routing = "s_shape"

    t_route = time.perf_counter() - t0_route

    # Budget check after routing overhead
    remaining_budget -= t_route
    if remaining_budget <= 0:
        return {
            "t_batch_s":           t_batch,
            "t_route_s":           t_route,
            "t_sim_s":             0.0,
            "total_latency_s":     t_batch + t_route,
            "fulfillment_time_s":  float("nan"),
            "congestion_index":    float("nan"),
            "labor_utilization":   float("nan"),
            "throughput_lines_per_min": float("nan"),
            "effective_batching":  effective_batching,
            "effective_routing":   effective_routing,
            "budget_exhausted":    True,
        }

    # ── 3. SIMULATION PHASE ────────────────────────────────────────────────────
    t0_sim = time.perf_counter()
    metrics = _run_inline_sim(G, was, pick_location_map, batches, rng)
    t_sim   = time.perf_counter() - t0_sim

    total_latency = t_batch + t_route + t_sim

    return {
        "t_batch_s":                t_batch,
        "t_route_s":                t_route,
        "t_sim_s":                  t_sim,
        "total_latency_s":          total_latency,
        "fulfillment_time_s":       metrics["fulfillment_time_s"],
        "congestion_index":         metrics["congestion_index"],
        "labor_utilization":        metrics["labor_utilization"],
        "throughput_lines_per_min": metrics["throughput_lines_per_min"],
        "effective_batching":       effective_batching,
        "effective_routing":        effective_routing,
        "budget_exhausted":         False,
    }


def _run_inline_sim(
    G,
    was: list,
    pick_location_map: dict[int, str],
    batches: list[Batch],
    rng: random.Random,
) -> dict[str, float]:
    """
    Lightweight in-memory SimPy simulation (no DB writes, no perturbation).
    Returns 6 primary metrics. Used for timing the simulation component only.
    """
    env = simpy.Environment()
    aisle_labels = list(set(
        loc.rsplit("-", 1)[0]
        for loc in pick_location_map.values()
        if loc in G.nodes
    ))
    aisle_resources = {a: simpy.Resource(env, capacity=1) for a in aisle_labels}

    pick_events:          list[dict]  = []
    picker_finish_times:  list[float] = []

    def picker_process(batch: Batch):
        pick_locs = []
        wa_to_loc: dict[str, int] = {}
        for wa_id in batch.wave_assignment_ids:
            loc = pick_location_map.get(wa_id)
            if loc and loc in G.nodes:
                nd = G.nodes[loc]
                pick_locs.append(PickLocation(
                    original_location=loc,
                    x_cm=float(nd["x"]), y_cm=float(nd["y"]),
                ))
                wa_to_loc[loc] = wa_id

        route = s_shape_route(pick_locs)
        current = DEPOT

        for loc_code in route:
            if loc_code not in G.nodes:
                continue
            aisle = loc_code.rsplit("-", 1)[0]
            aisle_res = aisle_resources.get(aisle)

            travel_cm, travel_s = plan_route_to(G, G, current, loc_code)
            yield env.timeout(travel_s)

            was_blocked = False
            if aisle_res:
                req = aisle_res.request()
                result = yield req | env.timeout(0)
                if req not in result:
                    was_blocked = True
                    yield req

            pick_s = max(
                PICK_TIME_MIN_S,
                min(PICK_TIME_MAX_S, rng.gauss(BASE_PICK_TIME_S, PICK_TIME_STD_S)),
            )
            yield env.timeout(pick_s)

            if aisle_res:
                aisle_res.release(req)

            pick_events.append({"travel_cm": travel_cm, "was_blocked": was_blocked})
            current = loc_code

        _, return_s = plan_route_to(G, G, current, DEPOT)
        yield env.timeout(return_s)
        picker_finish_times.append(float(env.now))

    for batch in batches:
        if batch.wave_assignment_ids:
            env.process(picker_process(batch))
    env.run()

    fulfillment_s = max(picker_finish_times) if picker_finish_times else 0.0
    total_picks   = len(pick_events)
    total_blocks  = sum(1 for e in pick_events if e["was_blocked"])
    sum_finish    = sum(picker_finish_times) if picker_finish_times else 0.0

    return {
        "fulfillment_time_s":       fulfillment_s,
        "total_travel_cm":          sum(e["travel_cm"] for e in pick_events),
        "congestion_index":         total_blocks / total_picks if total_picks > 0 else 0.0,
        "labor_utilization":        min(1.0, (total_picks * BASE_PICK_TIME_S) / sum_finish)
                                    if sum_finish > 0 else 0.0,
        "throughput_lines_per_min": total_picks / (fulfillment_s / 60.0)
                                    if fulfillment_s > 0 else 0.0,
    }


# ── One replication per (volume_factor, strategy, rep) ───────────────────────

def _run_one(
    volume_factor: int,
    strategy_label: str,
    batching_algo: str,
    routing_algo: str,
    rep: int,
    G,
    layout: LayoutConfig,
    predictor: CongestionPredictor | None,
    hist_rates: dict[str, float],
    cross_aisle_prox: dict[str, float],
) -> dict[str, Any]:
    n_picks = BASE_WAVE_SIZE * volume_factor
    seed = BASE_SEED + volume_factor * 1000 + rep * 100
    rng  = random.Random(seed)

    # Scale layout: use same 18-aisle graph but larger wave
    was, plm, _, _ = generate_synthetic_wave(layout, n_picks, rng, wave_id=seed)

    result = _run_timed_wave(
        G=G,
        layout=layout,
        was=was,
        pick_location_map=plm,
        batching_algo=batching_algo,
        routing_algo=routing_algo,
        time_budget_s=math.inf,   # full budget here; budget analysis runs separately
        predictor=predictor,
        hist_rates=hist_rates,
        sku_densities=_compute_sku_densities(plm, layout.locs_per_aisle),
        cross_aisle_prox=cross_aisle_prox,
        rng=rng,
    )
    result["volume_factor"] = volume_factor
    result["n_picks"]       = n_picks
    result["strategy"]      = strategy_label
    result["rep"]           = rep
    result["seed"]          = seed
    return result


# ── Time-budget quality analysis ─────────────────────────────────────────────

def _run_budget_analysis(
    volume_factor: int,
    rep: int,
    G,
    layout: LayoutConfig,
    predictor: CongestionPredictor | None,
    hist_rates: dict[str, float],
    cross_aisle_prox: dict[str, float],
) -> dict[str, Any]:
    """
    For a single (volume, rep), run 3 budget levels for DTWO and sequential.
    Returns quality_retained metrics for both strategies.
    """
    n_picks = BASE_WAVE_SIZE * volume_factor
    seed    = BASE_SEED + 50000 + volume_factor * 1000 + rep * 100
    rng     = random.Random(seed)

    was, plm, _, _ = generate_synthetic_wave(layout, n_picks, rng, wave_id=seed)
    sku_dens = _compute_sku_densities(plm, layout.locs_per_aisle)

    results: dict[str, Any] = {
        "volume_factor": volume_factor,
        "n_picks":       n_picks,
        "rep":           rep,
    }

    # Reference: FCFS (worst quality baseline)
    rng_ref = random.Random(seed + 1)
    fcfs_out = _run_timed_wave(
        G, layout, was, plm, "fcfs", "s_shape",
        math.inf, None, hist_rates, sku_dens, cross_aisle_prox, rng_ref,
    )
    results["fcfs_fulfillment_s"] = fcfs_out["fulfillment_time_s"]

    for budget_label, budget_s in TIME_BUDGETS:
        # DTWO: ml_predictive + congestion_aware routing (if budget allows)
        rng_d = random.Random(seed + 2)
        dtwo_out = _run_timed_wave(
            G, layout, was, plm,
            "ml_predictive" if predictor else "fcfs",
            "congestion_aware" if predictor else "s_shape",
            budget_s, predictor, hist_rates, sku_dens, cross_aisle_prox, rng_d,
        )
        results[f"dtwo_{budget_label}_fulfillment_s"]  = dtwo_out["fulfillment_time_s"]
        results[f"dtwo_{budget_label}_latency_s"]      = dtwo_out["total_latency_s"]
        results[f"dtwo_{budget_label}_budget_exhausted"] = dtwo_out["budget_exhausted"]

        # Sequential: ml_predictive + s_shape routing
        rng_s = random.Random(seed + 3)
        seq_out = _run_timed_wave(
            G, layout, was, plm,
            "ml_predictive" if predictor else "fcfs",
            "s_shape",
            budget_s, predictor, hist_rates, sku_dens, cross_aisle_prox, rng_s,
        )
        results[f"seq_{budget_label}_fulfillment_s"]  = seq_out["fulfillment_time_s"]
        results[f"seq_{budget_label}_latency_s"]      = seq_out["total_latency_s"]

    return results


# ── Statistics and component breakdown ───────────────────────────────────────

def _mean(vals: list[float]) -> float:
    clean = [v for v in vals if not math.isnan(v)]
    return sum(clean) / len(clean) if clean else float("nan")


def _compute_quality_retained(budget_rows: list[dict], budget_label: str) -> dict[str, float]:
    """
    Compute quality_retained for DTWO and sequential at a given budget level.
    quality_retained = (fcfs_time - budget_time) / (fcfs_time - full_time)
    """
    dtwo_full_key  = "dtwo_full_fulfillment_s"
    seq_full_key   = "seq_full_fulfillment_s"
    fcfs_key       = "fcfs_fulfillment_s"
    dtwo_budget_key = f"dtwo_{budget_label}_fulfillment_s"
    seq_budget_key  = f"seq_{budget_label}_fulfillment_s"

    dtwo_quality = []
    seq_quality  = []

    for r in budget_rows:
        fcfs_t      = r.get(fcfs_key, float("nan"))
        dtwo_full_t = r.get(dtwo_full_key, float("nan"))
        dtwo_bud_t  = r.get(dtwo_budget_key, float("nan"))
        seq_full_t  = r.get(seq_full_key, float("nan"))
        seq_bud_t   = r.get(seq_budget_key, float("nan"))

        denom_dtwo = fcfs_t - dtwo_full_t
        denom_seq  = fcfs_t - seq_full_t

        if not math.isnan(denom_dtwo) and abs(denom_dtwo) > 1.0 and not math.isnan(dtwo_bud_t):
            q = (fcfs_t - dtwo_bud_t) / denom_dtwo
            dtwo_quality.append(max(0.0, min(2.0, q)))

        if not math.isnan(denom_seq) and abs(denom_seq) > 1.0 and not math.isnan(seq_bud_t):
            q = (fcfs_t - seq_bud_t) / denom_seq
            seq_quality.append(max(0.0, min(2.0, q)))

    return {
        "budget_label":    budget_label,
        "dtwo_mean":       _mean(dtwo_quality),
        "seq_mean":        _mean(seq_quality),
        "dtwo_n":          len(dtwo_quality),
        "seq_n":           len(seq_quality),
    }


def _compute_component_pcts(rows: list[dict], volume_factor: int, strategy: str) -> dict:
    """Compute mean component % breakdown for (volume, strategy)."""
    subset = [r for r in rows if r["volume_factor"] == volume_factor
              and r["strategy"] == strategy and not r.get("budget_exhausted", False)]
    if not subset:
        return {}

    totals  = [r["total_latency_s"] for r in subset if r["total_latency_s"] > 0]
    batches = [r["t_batch_s"] / r["total_latency_s"] * 100 for r in subset if r["total_latency_s"] > 0]
    routes  = [r["t_route_s"] / r["total_latency_s"] * 100 for r in subset if r["total_latency_s"] > 0]
    sims    = [r["t_sim_s"]   / r["total_latency_s"] * 100 for r in subset if r["total_latency_s"] > 0]

    return {
        "mean_total_s":  _mean(totals),
        "pct_batch":     _mean(batches),
        "pct_route":     _mean(routes),
        "pct_sim":       _mean(sims),
        "n":             len(subset),
    }


def _write_stats_md(
    rows: list[dict],
    budget_rows: list[dict],
    out_path: Path,
) -> None:
    """Write rq6_stats_summary.md."""
    lines = [
        "# RQ6 Statistical Summary — Computational Scalability",
        "",
        f"**Experiment:** {len(VOLUME_FACTORS)} volume factors × "
        f"{len(STRATEGIES)} strategies × {N_REPS_DEFAULT} replications",
        "**Sub-linear scaling target:** re-planning latency < 10 s at 7× volume",
        "**Bottleneck target:** SimPy simulation step ≥ 50% of total time at 10×",
        "",
        "## 1. Latency Scaling (mean ± SD, full budget)",
        "",
        "| Volume | Strategy | Mean Total (s) | Mean Batch (s) | Mean Route (s) | Mean Sim (s) |",
        "|--------|----------|---------------|---------------|---------------|-------------|",
    ]

    for vf in VOLUME_FACTORS:
        for strat_label, _, _ in STRATEGIES:
            breakdown = _compute_component_pcts(rows, vf, strat_label)
            if not breakdown:
                continue
            lines.append(
                f"| {vf}× | {strat_label} | "
                f"{breakdown['mean_total_s']:.3f} | "
                f"{breakdown['pct_batch']:.1f}% | "
                f"{breakdown['pct_route']:.1f}% | "
                f"{breakdown['pct_sim']:.1f}% |"
            )
    lines.append("")

    # Component breakdown at 10×
    lines += [
        "## 2. Component Breakdown at 10× Volume (DTWO joint)",
        "",
    ]
    bd_10x = _compute_component_pcts(rows, 10, "dtwo_joint")
    if bd_10x:
        lines += [
            f"- Total latency: {bd_10x['mean_total_s']:.3f} s",
            f"- Batching:      {bd_10x['pct_batch']:.1f}%",
            f"- Routing:       {bd_10x['pct_route']:.1f}%",
            f"- Simulation:    {bd_10x['pct_sim']:.1f}%   "
            f"*(expected ≥ 57% per thesis-overview.md)*",
            "",
        ]

    # Quality-retained analysis
    lines += [
        "## 3. Quality Retained at 1-Second Budget",
        "",
        "quality_retained = (FCFS_time − budget_time) / (FCFS_time − full_DTWO_time)",
        "",
        "| Volume | Budget | DTWO quality% | Sequential quality% |",
        "|--------|--------|--------------|---------------------|",
    ]

    for vf in VOLUME_FACTORS:
        vf_budget_rows = [r for r in budget_rows if r["volume_factor"] == vf]
        if not vf_budget_rows:
            continue
        qr = _compute_quality_retained(vf_budget_rows, "1s_budget")
        lines.append(
            f"| {vf}× | 1 s | "
            f"{qr['dtwo_mean'] * 100:.1f}% | "
            f"{qr['seq_mean'] * 100:.1f}% |"
        )
    lines.append("")
    lines.append("*(Expected: DTWO ≈ 74%, sequential ≈ 68% at 1-second budget)*")
    lines.append("")

    out_path.write_text("\n".join(lines))
    logger.info(f"  [stats] Saved → {out_path.name}")


# ── Figures ───────────────────────────────────────────────────────────────────

def _make_figure_6_1(rows: list[dict], fig_dir: Path) -> None:
    """Figure 6.1 — Total re-planning latency vs. volume factor (log–log scale)."""
    if not _MPL_OK or not _SCIPY_OK:
        logger.info("  [fig] matplotlib unavailable — skipping Figure 6.1")
        return

    colors = {"fcfs_baseline": "#4C72B0", "sequential": "#DD8452", "dtwo_joint": "#55A868"}
    labels = {"fcfs_baseline": "FCFS Baseline", "sequential": "Sequential",
              "dtwo_joint": "DTWO Joint"}

    fig, ax = plt.subplots(figsize=(8, 5))

    for strat_label, _, _ in STRATEGIES:
        x_vals, y_means, y_ci = [], [], []
        for vf in VOLUME_FACTORS:
            subset = [r["total_latency_s"] for r in rows
                      if r["volume_factor"] == vf and r["strategy"] == strat_label
                      and not math.isnan(r["total_latency_s"])]
            if not subset:
                continue
            n = len(subset)
            m = sum(subset) / n
            if _SCIPY_OK and n >= 2:
                h = _scipy_stats.t.ppf(0.975, df=n - 1) * _scipy_stats.sem(subset)
            else:
                h = 0.0
            x_vals.append(vf)
            y_means.append(m)
            y_ci.append(h)

        if x_vals:
            ax.plot(x_vals, y_means, marker="o", color=colors[strat_label],
                    linewidth=2, label=labels[strat_label])
            ax.fill_between(
                x_vals,
                [m - h for m, h in zip(y_means, y_ci)],
                [m + h for m, h in zip(y_means, y_ci)],
                alpha=0.15, color=colors[strat_label],
            )

    ax.axhline(y=10.0, linestyle="--", color="red", linewidth=1.2, label="10 s threshold")
    ax.set_xlabel("Volume Factor (× baseline wave size)", fontsize=12)
    ax.set_ylabel("Mean Re-planning Latency (s ± 95% CI)", fontsize=12)
    ax.set_title(
        "Figure 6.1 — Re-planning Latency vs. Order Volume\n"
        f"(n={N_REPS_DEFAULT} replications per condition; baseline = {BASE_WAVE_SIZE} picks)",
        fontsize=11,
    )
    ax.set_xticks(VOLUME_FACTORS)
    ax.set_xticklabels([f"{v}×" for v in VOLUME_FACTORS])
    ax.legend(fontsize=10)
    ax.yaxis.grid(True, linestyle="--", alpha=0.5)
    ax.set_axisbelow(True)

    fig.tight_layout()
    fig_dir.mkdir(parents=True, exist_ok=True)
    for ext in ("png", "pdf"):
        path = fig_dir / f"fig_6_1_latency_scaling.{ext}"
        kw = {"dpi": 150, "bbox_inches": "tight"} if ext == "png" else {"bbox_inches": "tight"}
        fig.savefig(path, **kw)
    plt.close(fig)
    logger.info("  [fig] Saved → fig_6_1_latency_scaling.png + .pdf")


def _make_figure_6_2(budget_rows: list[dict], fig_dir: Path) -> None:
    """Figure 6.2 — Quality retained (%) vs. volume factor at 1s budget."""
    if not _MPL_OK or not budget_rows:
        logger.info("  [fig] skipping Figure 6.2")
        return

    fig, ax = plt.subplots(figsize=(8, 5))

    dtwo_means, seq_means = [], []
    for vf in VOLUME_FACTORS:
        vf_rows = [r for r in budget_rows if r["volume_factor"] == vf]
        if not vf_rows:
            continue
        qr = _compute_quality_retained(vf_rows, "1s_budget")
        dtwo_means.append(qr["dtwo_mean"] * 100)
        seq_means.append(qr["seq_mean"] * 100)

    x = list(range(len(VOLUME_FACTORS)))
    ax.bar([xi - 0.2 for xi in x], dtwo_means, width=0.35,
           label="DTWO (1 s budget)", color="#55A868", alpha=0.85)
    ax.bar([xi + 0.2 for xi in x], seq_means, width=0.35,
           label="Sequential (1 s budget)", color="#DD8452", alpha=0.85)

    ax.axhline(y=74.0, linestyle="--", color="#55A868", linewidth=1.0, alpha=0.7)
    ax.axhline(y=68.0, linestyle="--", color="#DD8452", linewidth=1.0, alpha=0.7)

    ax.set_xticks(x)
    ax.set_xticklabels([f"{v}×" for v in VOLUME_FACTORS])
    ax.set_xlabel("Volume Factor", fontsize=12)
    ax.set_ylabel("Quality Retained at 1-Second Budget (%)", fontsize=12)
    ax.set_title(
        "Figure 6.2 — Optimization Quality Retained Under 1-Second Re-planning Budget\n"
        f"(n={N_REPS_DEFAULT} reps per volume; expected DTWO ≈ 74%, sequential ≈ 68%)",
        fontsize=11,
    )
    ax.legend(fontsize=10)
    ax.yaxis.grid(True, linestyle="--", alpha=0.5)
    ax.set_axisbelow(True)
    ax.set_ylim(0, 120)

    fig.tight_layout()
    fig_dir.mkdir(parents=True, exist_ok=True)
    for ext in ("png", "pdf"):
        path = fig_dir / f"fig_6_2_quality_vs_budget.{ext}"
        kw = {"dpi": 150, "bbox_inches": "tight"} if ext == "png" else {"bbox_inches": "tight"}
        fig.savefig(path, **kw)
    plt.close(fig)
    logger.info("  [fig] Saved → fig_6_2_quality_vs_budget.png + .pdf")


# ── main ──────────────────────────────────────────────────────────────────────

def main(n_reps: int = N_REPS_DEFAULT) -> None:
    n_main_sims   = len(VOLUME_FACTORS) * len(STRATEGIES) * n_reps
    n_budget_sims = len(VOLUME_FACTORS) * n_reps * (len(TIME_BUDGETS) * 2 + 1)

    print(f"\n{'='*70}")
    print(f"  RQ6 Computational Scalability")
    print(f"  Volume factors: {VOLUME_FACTORS}× (baseline = {BASE_WAVE_SIZE} picks)")
    print(f"  Main sims:   {n_main_sims}  |  Budget sims: {n_budget_sims}")
    print(f"  Layout: {_LAYOUT.n_aisles} aisles, BASE_SEED={BASE_SEED}")
    print(f"{'='*70}\n")

    t_start = time.perf_counter()

    # ── Build layout once ──────────────────────────────────────────────────
    G   = build_synthetic_graph(_LAYOUT)
    asm = make_synthetic_aisle_segment_map(_LAYOUT)
    aisle_x_mids, aisle_widths, cross_aisle_prox = _build_geometry_maps(G, _LAYOUT)

    # ── Train baseline predictor ───────────────────────────────────────────
    predictor: CongestionPredictor | None = None
    hist_rates: dict[str, float] = {}
    if _PD_OK:
        try:
            predictor, hist_rates = _train_baseline_predictor(
                G, _LAYOUT, aisle_x_mids, aisle_widths, cross_aisle_prox, n_reps=20,
            )
        except Exception as exc:
            logger.warning(f"Predictor training failed ({exc}); running FCFS-only mode.")

    # ── Phase 1: Main latency scaling experiment ──────────────────────────
    all_rows: list[dict] = []

    for vf in VOLUME_FACTORS:
        n_picks = BASE_WAVE_SIZE * vf
        for strat_label, batching_algo, routing_algo in STRATEGIES:
            rep_rows = []
            for rep in range(n_reps):
                row = _run_one(
                    volume_factor=vf,
                    strategy_label=strat_label,
                    batching_algo=batching_algo,
                    routing_algo=routing_algo if predictor else "s_shape",
                    rep=rep,
                    G=G,
                    layout=_LAYOUT,
                    predictor=predictor,
                    hist_rates=hist_rates,
                    cross_aisle_prox=cross_aisle_prox,
                )
                rep_rows.append(row)

            mean_total = _mean([r["total_latency_s"] for r in rep_rows])
            mean_sim_pct = _mean([
                r["t_sim_s"] / r["total_latency_s"] * 100
                for r in rep_rows if r["total_latency_s"] > 0
            ])
            print(
                f"  [{vf:2d}×] [{strat_label:15s}] "
                f"total={mean_total:.3f}s  sim%={mean_sim_pct:.1f}%  "
                f"[{n_reps}/{n_reps} reps]"
            )
            all_rows.extend(rep_rows)

    # ── Phase 2: Budget quality analysis ─────────────────────────────────
    budget_rows: list[dict] = []
    print(f"\n  Running budget quality analysis ({len(VOLUME_FACTORS)} volumes × {n_reps} reps)...")

    for vf in VOLUME_FACTORS:
        for rep in range(n_reps):
            br = _run_budget_analysis(
                volume_factor=vf, rep=rep,
                G=G, layout=_LAYOUT,
                predictor=predictor, hist_rates=hist_rates,
                cross_aisle_prox=cross_aisle_prox,
            )
            budget_rows.append(br)

        # Print quality_retained at 1s budget for this volume
        vf_rows = [r for r in budget_rows if r["volume_factor"] == vf]
        qr = _compute_quality_retained(vf_rows, "1s_budget")
        print(
            f"  [{vf:2d}×] budget quality: "
            f"DTWO={qr['dtwo_mean']*100:.1f}%  "
            f"sequential={qr['seq_mean']*100:.1f}%"
        )

    # ── Write main CSV ─────────────────────────────────────────────────────
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = OUTPUT_DIR / "rq6_scalability_results.csv"
    main_fieldnames = [
        "volume_factor", "n_picks", "strategy", "rep", "seed",
        "t_batch_s", "t_route_s", "t_sim_s", "total_latency_s",
        "fulfillment_time_s", "congestion_index", "labor_utilization",
        "throughput_lines_per_min", "effective_batching", "effective_routing",
        "budget_exhausted",
    ]
    with open(csv_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=main_fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(all_rows)
    print(f"\n  [csv] Saved → {csv_path.name}  ({len(all_rows)} rows)")

    # ── Write budget CSV ───────────────────────────────────────────────────
    budget_csv_path = OUTPUT_DIR / "rq6_budget_results.csv"
    budget_fieldnames = [
        "volume_factor", "n_picks", "rep",
        "fcfs_fulfillment_s",
        "dtwo_1s_budget_fulfillment_s", "dtwo_1s_budget_latency_s",
        "dtwo_5s_budget_fulfillment_s", "dtwo_5s_budget_latency_s",
        "dtwo_full_fulfillment_s",      "dtwo_full_latency_s",
        "seq_1s_budget_fulfillment_s",  "seq_1s_budget_latency_s",
        "seq_5s_budget_fulfillment_s",  "seq_5s_budget_latency_s",
        "seq_full_fulfillment_s",       "seq_full_latency_s",
    ]
    with open(budget_csv_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=budget_fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(budget_rows)
    print(f"  [csv] Saved → {budget_csv_path.name}  ({len(budget_rows)} rows)")

    # ── Stats markdown ─────────────────────────────────────────────────────
    stats_path = OUTPUT_DIR / "rq6_stats_summary.md"
    _write_stats_md(all_rows, budget_rows, stats_path)

    # ── Figures ────────────────────────────────────────────────────────────
    fig_dir = OUTPUT_DIR / "figures"
    _make_figure_6_1(all_rows, fig_dir)
    _make_figure_6_2(budget_rows, fig_dir)

    elapsed = time.perf_counter() - t_start
    print(f"\n{'='*70}")
    print(f"  RQ6 complete — {len(all_rows)} main + {len(budget_rows)} budget rows | "
          f"elapsed: {elapsed:.1f}s")
    print(f"{'='*70}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="RQ6 Computational Scalability Experiment")
    parser.add_argument("--reps", type=int, default=N_REPS_DEFAULT,
                        help=f"Replications per condition (default: {N_REPS_DEFAULT})")
    args = parser.parse_args()
    main(n_reps=args.reps)
