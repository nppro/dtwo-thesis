"""
RQ5 — Simulation Fidelity & Predictor Validity
===============================================
Can the digital twin generate sufficient synthetic training data for the congestion
predictor, and how does predictor accuracy degrade as the sim-to-real gap widens?

Experiment design
-----------------
  4 perturbation types × 6 severity levels × 30 replications (FCFS + DTWO each)
  = 720 condition simulations + 50 clean baseline replications for predictor training.
  Total ≈ 820 simulation runs.

Perturbation types and severity ranges:
  pick_time_variance   — scale factor on PICK_TIME_STD_S (0.0–0.50 added CV)
  stock_out_rate       — fraction of picks with missing item (0.0–0.15)
  equipment_breakdown  — breakdown events per hour per picker (0–5)
  arrival_burstiness   — CV of wave-size distribution (0.3–1.5)

Workflow per replication:
  1. FCFS condition:  form_fcfs_batches → perturbed sim → observations + fulfillment time
  2. DTWO condition:  form_congestion_aware_batches (predictor) → same perturbed sim → fulfillment time
  3. Score predictor on FCFS observations (unbiased natural blocking signal)
  4. Record: F1, AUC, improvement%, perturbation condition

R² analysis (expected R² ≈ 0.81):
  Fit linear model: pct_improvement ~ predictor_f1
  Across all (type × severity) mean-aggregated conditions.

Expected results (thesis-overview.md):
  F1 > 0.80 up to 30% perturbation for most types.
  Equipment breakdowns primary fidelity threat (F1 < 0.70 at 3/hr).
  R² ≈ 0.81 linking predictor F1 to fulfillment-time improvement.

Outputs:
  OUTPUT_DIR/rq5_fidelity_results.csv
  OUTPUT_DIR/rq5_stats_summary.md
  OUTPUT_DIR/figures/fig_5_1_f1_degradation.png + .pdf
  OUTPUT_DIR/figures/fig_5_2_r2_scatter.png + .pdf

DB: Not required. All simulation is fully in-memory (synthetic layout, SimPy only).

BASE_SEED = 5000. Seed formula:
  seed = BASE_SEED + rep * 1000 + type_idx * 100 + severity_idx * 10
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
from dataclasses import dataclass, field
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
from agents.routing import DEPOT, PickLocation, plan_route_to, s_shape_route
from agents.batching import (
    TROLLEY_CAPACITY,
    AisleFeatures,
    Batch,
    compute_aisle_features_snapshot,
    form_congestion_aware_batches,
    form_fcfs_batches,
)
from agents.congestion_predictor import CongestionPredictor
from agents.feature_engineering import EXPECTED_FEATURES

# ── optional scipy / matplotlib ───────────────────────────────────────────────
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
logger = logging.getLogger("dtwo.scripts.run_rq5_fidelity")

# ── experiment constants ───────────────────────────────────────────────────────
BASE_SEED         = 5000
N_REPS_DEFAULT    = 30
N_BASELINE_REPS   = 50          # clean reps for predictor training
BASE_WAVE_SIZE    = 50          # picks per synthetic wave at baseline
N_PICKERS         = 5           # pickers per wave (consistent with RQ4)
BREAKDOWN_MEAN_S  = 5 * 60.0   # mean breakdown downtime: 5 minutes
STOCK_CHECK_S     = 2.0         # time wasted at empty shelf (seconds)

# Synthetic warehouse layout (same as RQ4 standard)
_LAYOUT = LayoutConfig(n_aisles=18, n_cross_aisles=2, n_corridors=3)

# Perturbation type definitions
PERTURBATION_TYPES = [
    "pick_time_variance",
    "stock_out_rate",
    "equipment_breakdown",
    "arrival_burstiness",
]

# Severity levels per type
SEVERITY_LEVELS: dict[str, list[float]] = {
    "pick_time_variance":  [0.0, 0.10, 0.20, 0.30, 0.40, 0.50],
    "stock_out_rate":      [0.0, 0.03, 0.06, 0.09, 0.12, 0.15],
    "equipment_breakdown": [0.0, 1.0,  2.0,  3.0,  4.0,  5.0],
    "arrival_burstiness":  [0.3, 0.6,  0.9,  1.2,  1.5,  1.8],
}

# DTWO batching hyperparameters (matches RQ1 dtwo_joint)
DTWO_PENALTY_WEIGHT  = 1.5
DTWO_BALANCE_WEIGHT  = 0.1

_SEP = "─" * 88


# ── Geometry helpers ───────────────────────────────────────────────────────────

def _build_geometry_maps(
    G,
    layout: LayoutConfig,
) -> tuple[dict[str, float], dict[str, float], dict[str, float]]:
    """
    Extract per-aisle geometry from graph node attributes.

    Returns
    -------
    aisle_x_mids : dict[str, float]  — aisle_label → x midpoint (cm)
    aisle_widths : dict[str, float]  — aisle_label → width for proximity radius
    cross_aisle_prox : dict[str, float]  — aisle_label → dist to nearest corridor (cm)
    """
    aisle_x_mids: dict[str, float] = {}
    corridor_xs: list[float] = []

    for node, data in G.nodes(data=True):
        nt = data.get("node_type", "")
        if nt == "loc":
            aisle = node.rsplit("-", 1)[0]
            aisle_x_mids[aisle] = float(data["x"])
        elif nt == "nav":
            corridor_xs.append(float(data["x"]))

    # De-duplicate corridor x positions
    corridor_xs_unique = sorted(set(round(x, 1) for x in corridor_xs))

    cross_aisle_prox: dict[str, float] = {}
    aisle_widths: dict[str, float] = {}
    for aisle, x_mid in aisle_x_mids.items():
        prox = min(abs(x_mid - cx) for cx in corridor_xs_unique) if corridor_xs_unique else 0.0
        cross_aisle_prox[aisle] = prox
        aisle_widths[aisle] = float(layout.aisle_spacing_cm)

    return aisle_x_mids, aisle_widths, cross_aisle_prox


def _compute_sku_densities(
    pick_location_map: dict[int, str],
    locs_per_aisle: int,
) -> dict[str, float]:
    """Compute sku_density = (picks in aisle) / locs_per_aisle for each aisle."""
    picks_per_aisle: dict[str, int] = {}
    for loc in pick_location_map.values():
        aisle = loc.rsplit("-", 1)[0]
        picks_per_aisle[aisle] = picks_per_aisle.get(aisle, 0) + 1

    return {
        aisle: count / max(locs_per_aisle, 1)
        for aisle, count in picks_per_aisle.items()
    }


def _compute_active_pickers_radius(
    observations: list[dict],
    aisle_x_mids: dict[str, float],
    aisle_widths: dict[str, float],
) -> list[int]:
    """
    Compute active_pickers_radius for each observation (same algorithm
    as feature_engineering._compute_active_pickers_radius).

    For each observation i, count OTHER observations j where:
      |departure_time_i - departure_time_j| ≤ 0.5 s
      |x_mid_i - x_mid_j| < 2 × aisle_width_i
    """
    n = len(observations)
    counts = [0] * n

    times  = [obs["departure_time_s"] for obs in observations]
    x_mids = [aisle_x_mids.get(obs["aisle_label"], 0.0) for obs in observations]
    widths = [aisle_widths.get(obs["aisle_label"], 50.0) for obs in observations]

    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            if abs(times[i] - times[j]) <= 0.5 and abs(x_mids[i] - x_mids[j]) < 2.0 * widths[i]:
                counts[i] += 1

    return counts


# ── Core perturbed SimPy simulation ──────────────────────────────────────────

def _run_perturbed_sim(
    G,
    layout: LayoutConfig,
    was: list,
    pick_location_map: dict[int, str],
    batches: list[Batch],
    perturbation_type: str,
    severity: float,
    rng: random.Random,
) -> tuple[dict[str, float], list[dict]]:
    """
    Run one picking wave simulation with optional perturbation.

    Returns
    -------
    metrics : dict with keys:
        fulfillment_time_s, total_travel_cm, total_blocks,
        congestion_index, labor_utilization, throughput_lines_per_min
    observations : list of dicts, one per pick attempt:
        {aisle_label, departure_time_s, occupancy, was_blocked}

    Perturbation hooks (keyed by perturbation_type):
      pick_time_variance  : std = PICK_TIME_STD_S * (1 + severity)
      stock_out_rate      : Bernoulli(severity) skip per pick
      equipment_breakdown : Poisson breakdown delays between picks
      arrival_burstiness  : n_picks varied (handled by caller)
      (None / severity=0) : baseline behaviour
    """
    env = simpy.Environment()

    # One SimPy Resource per aisle (capacity=1, narrow aisle)
    aisle_labels = list(set(
        loc.rsplit("-", 1)[0]
        for loc in pick_location_map.values()
        if loc in G.nodes
    ))
    aisle_resources: dict[str, simpy.Resource] = {
        a: simpy.Resource(env, capacity=1) for a in aisle_labels
    }

    observations: list[dict] = []
    pick_events:  list[dict] = []
    picker_finish_times: list[float] = []

    def picker_process(batch: Batch) -> Any:
        # Build pick location list for s_shape routing
        pick_locs: list[PickLocation] = []
        wa_to_loc: dict[str, int] = {}

        for wa_id in batch.wave_assignment_ids:
            loc = pick_location_map.get(wa_id)
            if loc is None or loc not in G.nodes:
                continue
            nd = G.nodes[loc]
            pick_locs.append(PickLocation(
                original_location=loc,
                x_cm=float(nd["x"]),
                y_cm=float(nd["y"]),
            ))
            wa_to_loc[loc] = wa_id

        route = s_shape_route(pick_locs)   # list[str] of location codes
        current = DEPOT

        for loc_code in route:
            if loc_code not in G.nodes:
                continue

            aisle = loc_code.rsplit("-", 1)[0]
            aisle_res = aisle_resources.get(aisle)

            # ── Dispatch snapshot (pre-travel, pre-entry) ──────────────────
            occ = (
                len(aisle_res.users) + len(aisle_res.queue)
                if aisle_res else 0
            )
            dep_time = float(env.now)

            # ── Travel to pick location ────────────────────────────────────
            travel_cm, travel_s = plan_route_to(G, G, current, loc_code)

            # Equipment breakdown: Poisson events during travel
            if perturbation_type == "equipment_breakdown" and severity > 0:
                # Probability of breakdown during this travel segment
                segment_hours = travel_s / 3600.0
                p_break = 1.0 - math.exp(-severity * segment_hours)
                if rng.random() < p_break:
                    yield env.timeout(rng.expovariate(1.0 / BREAKDOWN_MEAN_S))

            yield env.timeout(travel_s)

            # Stock-out: picker checks empty shelf, wastes time, skips pick
            if perturbation_type == "stock_out_rate" and rng.random() < severity:
                yield env.timeout(STOCK_CHECK_S)
                current = loc_code
                continue   # no blocking event

            # ── Aisle resource request ─────────────────────────────────────
            was_blocked = False
            if aisle_res is not None:
                req = aisle_res.request()
                result = yield req | env.timeout(0)
                if req not in result:
                    was_blocked = True
                    yield req

            # ── Pick (with perturbation to pick time) ──────────────────────
            if perturbation_type == "pick_time_variance":
                pick_std = PICK_TIME_STD_S * (1.0 + severity)
            else:
                pick_std = PICK_TIME_STD_S

            pick_s = max(
                PICK_TIME_MIN_S,
                min(PICK_TIME_MAX_S, rng.gauss(BASE_PICK_TIME_S, pick_std)),
            )
            yield env.timeout(pick_s)

            if aisle_res is not None:
                aisle_res.release(req)

            # Record observation and pick event
            observations.append({
                "aisle_label":      aisle,
                "departure_time_s": dep_time,
                "occupancy":        occ,
                "was_blocked":      was_blocked,
            })
            pick_events.append({
                "travel_cm":   travel_cm,
                "was_blocked": was_blocked,
            })
            current = loc_code

        # Return to depot
        _, return_s = plan_route_to(G, G, current, DEPOT)
        yield env.timeout(return_s)
        picker_finish_times.append(float(env.now))

    # Launch one picker process per batch
    for batch in batches:
        if batch.wave_assignment_ids:
            env.process(picker_process(batch))

    env.run()

    # ── Compute metrics ────────────────────────────────────────────────────
    fulfillment_s = max(picker_finish_times) if picker_finish_times else 0.0
    total_travel  = sum(e["travel_cm"] for e in pick_events)
    total_blocks  = sum(1 for e in pick_events if e["was_blocked"])
    total_picks   = len(pick_events)

    congestion_index  = total_blocks / total_picks if total_picks > 0 else 0.0
    sum_finish        = sum(picker_finish_times) if picker_finish_times else 0.0
    labor_util        = (
        min(1.0, (total_picks * BASE_PICK_TIME_S) / sum_finish)
        if sum_finish > 0 else 0.0
    )
    throughput        = (
        total_picks / (fulfillment_s / 60.0) if fulfillment_s > 0 else 0.0
    )

    metrics = {
        "fulfillment_time_s":      fulfillment_s,
        "total_travel_cm":         total_travel,
        "total_blocks":            total_blocks,
        "congestion_index":        congestion_index,
        "labor_utilization":       labor_util,
        "throughput_lines_per_min": throughput,
    }
    return metrics, observations


# ── Baseline: train predictor on clean data ───────────────────────────────────

def _run_baseline_and_train_predictor(
    G,
    layout: LayoutConfig,
    aisle_x_mids: dict[str, float],
    aisle_widths: dict[str, float],
    cross_aisle_prox: dict[str, float],
    n_reps: int,
) -> tuple[CongestionPredictor, dict[str, float]]:
    """
    Run n_reps clean (no perturbation) simulations to:
      1. Collect blocking observations for GBT training
      2. Compute historical_blocking_rate per aisle

    Returns
    -------
    predictor : trained CongestionPredictor
    historical_blocking_rates : dict[str, float]  — aisle_label → blocking fraction
    """
    logger.info(f"Running {n_reps} clean baseline replications for predictor training...")
    all_obs: list[dict] = []

    for rep in range(n_reps):
        rng = random.Random(BASE_SEED + rep)
        was, plm, _, _ = generate_synthetic_wave(layout, BASE_WAVE_SIZE, rng, wave_id=rep)
        batches = form_fcfs_batches(was)
        _, obs = _run_perturbed_sim(
            G, layout, was, plm, batches,
            perturbation_type="none", severity=0.0, rng=rng,
        )
        sku_dens = _compute_sku_densities(plm, layout.locs_per_aisle)
        # Annotate observations with wave_size and static features
        for o in obs:
            o["wave_size"] = BASE_WAVE_SIZE
            o["sku_density"] = sku_dens.get(o["aisle_label"], 0.0)
            o["cross_aisle_proximity"] = cross_aisle_prox.get(o["aisle_label"], 0.0)
        all_obs.extend(obs)

    if not all_obs:
        raise RuntimeError("No baseline observations collected — cannot train predictor.")

    # Historical blocking rate per aisle (from baseline)
    aisle_blocks: dict[str, list[int]] = {}
    for o in all_obs:
        aisle = o["aisle_label"]
        if aisle not in aisle_blocks:
            aisle_blocks[aisle] = []
        aisle_blocks[aisle].append(int(o["was_blocked"]))

    historical_blocking_rates: dict[str, float] = {
        aisle: sum(vals) / len(vals)
        for aisle, vals in aisle_blocks.items()
    }

    # Compute active_pickers_radius for training set
    radius_list = _compute_active_pickers_radius(all_obs, aisle_x_mids, aisle_widths)

    # Build feature DataFrame for training
    if not _PD_OK:
        raise RuntimeError("pandas is required for predictor training.")

    rows = []
    for i, o in enumerate(all_obs):
        rows.append({
            "occupancy":               float(o["occupancy"]),
            "wave_size":               float(o.get("wave_size", BASE_WAVE_SIZE)),
            "time_since_release_s":    float(o["departure_time_s"]),
            "active_pickers_radius":   float(radius_list[i]),
            "sku_density":             float(o.get("sku_density", 0.0)),
            "cross_aisle_proximity":   float(o.get("cross_aisle_proximity", 0.0)),
            "historical_blocking_rate": float(
                historical_blocking_rates.get(o["aisle_label"], 0.0)
            ),
            "was_blocked":             int(o["was_blocked"]),
        })

    df = pd.DataFrame(rows)
    X = df[EXPECTED_FEATURES]
    y = df["was_blocked"]

    logger.info(
        f"Baseline complete: {len(X)} observations | "
        f"blocking_rate={y.mean():.3f} | "
        f"{len(historical_blocking_rates)} aisles"
    )

    predictor = CongestionPredictor()
    cv_metrics = predictor.train(X, y)
    logger.info(
        f"Predictor trained: CV F1={cv_metrics['cv_f1_mean']:.4f}±"
        f"{cv_metrics['cv_f1_std']:.4f} | "
        f"CV AUC={cv_metrics['cv_roc_auc_mean']:.4f}"
    )

    return predictor, historical_blocking_rates


# ── Build feature DataFrame from observations ────────────────────────────────

def _build_feature_df(
    observations: list[dict],
    n_picks: int,
    historical_blocking_rates: dict[str, float],
    sku_densities: dict[str, float],
    cross_aisle_prox: dict[str, float],
    aisle_x_mids: dict[str, float],
    aisle_widths: dict[str, float],
):
    """
    Build (X_df, y_series) from in-memory simulation observations.
    All 7 EXPECTED_FEATURES are computed.
    Returns (None, None) if no observations or pandas unavailable.
    """
    if not observations or not _PD_OK:
        return None, None

    radius_list = _compute_active_pickers_radius(observations, aisle_x_mids, aisle_widths)

    rows = []
    for i, o in enumerate(observations):
        aisle = o["aisle_label"]
        rows.append({
            "occupancy":               float(o["occupancy"]),
            "wave_size":               float(n_picks),
            "time_since_release_s":    float(o["departure_time_s"]),
            "active_pickers_radius":   float(radius_list[i]),
            "sku_density":             float(sku_densities.get(aisle, 0.0)),
            "cross_aisle_proximity":   float(cross_aisle_prox.get(aisle, 0.0)),
            "historical_blocking_rate": float(
                historical_blocking_rates.get(aisle, 0.0)
            ),
            "was_blocked":             int(o["was_blocked"]),
        })

    df = pd.DataFrame(rows)
    return df[EXPECTED_FEATURES], df["was_blocked"].astype(int)


# ── Run one (type, severity, replication) condition ──────────────────────────

def _run_one_condition(
    perturbation_type: str,
    severity: float,
    rep: int,
    type_idx: int,
    severity_idx: int,
    G,
    layout: LayoutConfig,
    predictor: CongestionPredictor,
    historical_blocking_rates: dict[str, float],
    aisle_x_mids: dict[str, float],
    aisle_widths: dict[str, float],
    cross_aisle_prox: dict[str, float],
) -> dict[str, Any]:
    """
    Run one FCFS + one DTWO replication for a given (type, severity, rep).
    Returns a dict of all recorded metrics for this replication.
    """
    seed = BASE_SEED + rep * 1000 + type_idx * 100 + severity_idx * 10
    rng_fcfs = random.Random(seed)
    rng_dtwo = random.Random(seed + 1)

    # ── Determine effective wave size (burstiness perturbation) ──────────────
    if perturbation_type == "arrival_burstiness" and severity > 0:
        cv = severity
        shape = max(0.01, 1.0 / (cv ** 2))
        scale = BASE_WAVE_SIZE * (cv ** 2)
        n_picks = max(5, min(BASE_WAVE_SIZE * 4, int(rng_fcfs.gammavariate(shape, scale))))
    else:
        n_picks = BASE_WAVE_SIZE

    # Generate synthetic wave (same picks used for both conditions)
    was, plm, _, _ = generate_synthetic_wave(layout, n_picks, rng_fcfs, wave_id=seed)

    sku_dens = _compute_sku_densities(plm, layout.locs_per_aisle)
    location_aisle_map = {loc: loc.rsplit("-", 1)[0] for loc in plm.values()}

    # ── FCFS condition ────────────────────────────────────────────────────────
    batches_fcfs = form_fcfs_batches(was)
    metrics_fcfs, obs_fcfs = _run_perturbed_sim(
        G, layout, was, plm, batches_fcfs,
        perturbation_type, severity, rng_fcfs,
    )

    # ── Predictor evaluation on FCFS observations ─────────────────────────────
    f1_score_val = float("nan")
    auc_val      = float("nan")
    n_blocked    = sum(1 for o in obs_fcfs if o["was_blocked"])

    if len(obs_fcfs) >= 10:
        X_test, y_test = _build_feature_df(
            obs_fcfs, n_picks, historical_blocking_rates,
            sku_dens, cross_aisle_prox, aisle_x_mids, aisle_widths,
        )
        if X_test is not None and y_test.sum() > 0 and y_test.sum() < len(y_test):
            try:
                eval_metrics = predictor.evaluate(X_test, y_test)
                f1_score_val = eval_metrics["f1"]
                auc_val      = eval_metrics["roc_auc"]
            except Exception as exc:
                logger.debug(f"Predictor eval failed: {exc}")

    # ── DTWO condition ────────────────────────────────────────────────────────
    # Same synthetic wave, predictor-guided batching
    aisle_features_snap = compute_aisle_features_snapshot(
        wave_assignments=was,
        aisle_segment_map={},       # not used in snapshot computation
        historical_blocking_rates=historical_blocking_rates,
        sku_densities=sku_dens,
        cross_aisle_proximities=cross_aisle_prox,
        time_since_release_s=0.0,
        location_aisle_map=location_aisle_map,
    )
    try:
        batches_dtwo = form_congestion_aware_batches(
            wave_assignments=was,
            predictor=predictor,
            aisle_features=aisle_features_snap,
            G=G,
            penalty_weight=DTWO_PENALTY_WEIGHT,
            balance_weight=DTWO_BALANCE_WEIGHT,
            location_aisle_map=location_aisle_map,
        )
    except Exception:
        # Fallback to FCFS if batching fails (e.g., graph issue)
        batches_dtwo = form_fcfs_batches(was)

    metrics_dtwo, _ = _run_perturbed_sim(
        G, layout, was, plm, batches_dtwo,
        perturbation_type, severity, rng_dtwo,
    )

    # ── Improvement% ─────────────────────────────────────────────────────────
    fcfs_t = metrics_fcfs["fulfillment_time_s"]
    dtwo_t = metrics_dtwo["fulfillment_time_s"]
    if fcfs_t > 0:
        pct_improvement = (fcfs_t - dtwo_t) / fcfs_t * 100.0
    else:
        pct_improvement = 0.0

    return {
        "perturbation_type":         perturbation_type,
        "severity":                  severity,
        "rep":                       rep,
        "seed":                      seed,
        "n_picks":                   n_picks,
        "n_obs_fcfs":                len(obs_fcfs),
        "n_blocked_fcfs":            n_blocked,
        "predictor_f1":              f1_score_val,
        "predictor_auc":             auc_val,
        "fulfillment_time_fcfs_s":   fcfs_t,
        "fulfillment_time_dtwo_s":   dtwo_t,
        "congestion_index_fcfs":     metrics_fcfs["congestion_index"],
        "congestion_index_dtwo":     metrics_dtwo["congestion_index"],
        "pct_improvement":           pct_improvement,
    }


# ── Statistics and reporting ─────────────────────────────────────────────────

def _mean(vals: list[float]) -> float:
    return sum(vals) / len(vals) if vals else float("nan")


def _compute_r2(rows: list[dict]) -> dict[str, Any]:
    """
    Fit linear regression: pct_improvement ~ predictor_f1
    across mean-aggregated (type, severity) conditions (severity > 0 only).
    Returns R², slope, intercept, p-value.
    """
    # Aggregate means per (type, severity) — exclude severity=0 (no perturbation)
    from collections import defaultdict
    groups: dict[tuple, list] = defaultdict(list)
    for r in rows:
        if r["severity"] > 0 and not math.isnan(r["predictor_f1"]):
            key = (r["perturbation_type"], r["severity"])
            groups[key].append((r["predictor_f1"], r["pct_improvement"]))

    if len(groups) < 3:
        return {"r2": float("nan"), "slope": float("nan"),
                "intercept": float("nan"), "p": float("nan"), "n": 0}

    x_vals = [_mean([p[0] for p in pts]) for pts in groups.values()]
    y_vals = [_mean([p[1] for p in pts]) for pts in groups.values()]
    n_pts  = len(x_vals)

    if not _SCIPY_OK or n_pts < 3:
        return {"r2": float("nan"), "slope": float("nan"),
                "intercept": float("nan"), "p": float("nan"), "n": n_pts}

    slope, intercept, r_value, p_value, _ = _scipy_stats.linregress(x_vals, y_vals)
    return {
        "r2":        round(r_value ** 2, 4),
        "slope":     round(slope, 4),
        "intercept": round(intercept, 4),
        "p":         round(p_value, 6),
        "n":         n_pts,
        "x_vals":    x_vals,
        "y_vals":    y_vals,
    }


def _write_stats_md(rows: list[dict], r2_result: dict, out_path: Path) -> None:
    """Write rq5_stats_summary.md with F1 degradation table and R² result."""
    from collections import defaultdict

    lines = [
        "# RQ5 Statistical Summary — Simulation Fidelity & Predictor Validity",
        "",
        "**Experiment:** 4 perturbation types × 6 severity levels × 30 replications",
        "**Layout:** 18-aisle synthetic warehouse (n_cross_aisles=2, n_corridors=3)",
        "**Predictor:** GBT trained on 50 clean baseline replications",
        "",
    ]

    for ptype in PERTURBATION_TYPES:
        type_rows = [r for r in rows if r["perturbation_type"] == ptype]
        if not type_rows:
            continue

        lines += [
            f"## {ptype.replace('_', ' ').title()}",
            "",
            "| Severity | n | Mean F1 | SD F1 | Mean AUC | Mean Improvement% |",
            "|----------|---|---------|-------|----------|-------------------|",
        ]

        severity_groups: dict[float, list[dict]] = defaultdict(list)
        for r in type_rows:
            severity_groups[r["severity"]].append(r)

        for sev in sorted(severity_groups.keys()):
            grp = severity_groups[sev]
            f1_vals = [r["predictor_f1"] for r in grp if not math.isnan(r["predictor_f1"])]
            auc_vals = [r["predictor_auc"] for r in grp if not math.isnan(r["predictor_auc"])]
            imp_vals = [r["pct_improvement"] for r in grp]
            n = len(grp)

            mean_f1  = _mean(f1_vals)
            sd_f1    = (statistics.stdev(f1_vals) if len(f1_vals) > 1 else 0.0)
            mean_auc = _mean(auc_vals)
            mean_imp = _mean(imp_vals)

            lines.append(
                f"| {sev:.2f} | {n} | {mean_f1:.4f} | {sd_f1:.4f} "
                f"| {mean_auc:.4f} | {mean_imp:.2f}% |"
            )
        lines.append("")

    # R² result
    lines += [
        "## R² Analysis: Predictor F1 vs. Fulfillment-Time Improvement",
        "",
        f"**Regression:** pct_improvement = {r2_result.get('slope', 'nan'):.3f} × F1 "
        f"+ {r2_result.get('intercept', 'nan'):.3f}",
        "",
        f"**R² = {r2_result.get('r2', 'nan'):.4f}** | "
        f"p = {r2_result.get('p', 'nan')} | "
        f"n = {r2_result.get('n', 0)} aggregated conditions",
        "",
        "> Expected: R² ≈ 0.81 (thesis-overview.md)",
        "",
    ]

    out_path.write_text("\n".join(lines))
    logger.info(f"  [stats] Saved → {out_path.name}")


# ── Figures ───────────────────────────────────────────────────────────────────

def _make_figure_5_1(rows: list[dict], fig_dir: Path) -> None:
    """Figure 5.1 — Predictor F1 vs. perturbation severity (one line per type)."""
    if not _MPL_OK or not _SCIPY_OK:
        logger.info("  [fig] matplotlib/numpy unavailable — skipping Figure 5.1")
        return

    from collections import defaultdict

    fig, axes = plt.subplots(2, 2, figsize=(12, 9))
    axes_flat = axes.flatten()

    colors = ["#4C72B0", "#DD8452", "#55A868", "#C44E52"]
    type_labels = {
        "pick_time_variance":  "Pick-Time Variance (CV added)",
        "stock_out_rate":      "Stock-Out Rate",
        "equipment_breakdown": "Equipment Breakdown (events/hr)",
        "arrival_burstiness":  "Arrival Burstiness (wave-size CV)",
    }

    for ax_idx, ptype in enumerate(PERTURBATION_TYPES):
        ax = axes_flat[ax_idx]
        type_rows = [r for r in rows if r["perturbation_type"] == ptype]
        if not type_rows:
            continue

        severity_groups: dict[float, list[float]] = defaultdict(list)
        for r in type_rows:
            if not math.isnan(r["predictor_f1"]):
                severity_groups[r["severity"]].append(r["predictor_f1"])

        severities = sorted(severity_groups.keys())
        means = [_mean(severity_groups[s]) for s in severities]
        ci_half = []
        for s in severities:
            vals = severity_groups[s]
            n = len(vals)
            if n >= 2 and _SCIPY_OK:
                se = _scipy_stats.sem(vals)
                h = _scipy_stats.t.ppf(0.975, df=n - 1) * se
            else:
                h = 0.0
            ci_half.append(h)

        ax.plot(severities, means, marker="o", color=colors[ax_idx], linewidth=2, markersize=6)
        ax.fill_between(
            severities,
            [m - h for m, h in zip(means, ci_half)],
            [m + h for m, h in zip(means, ci_half)],
            alpha=0.2, color=colors[ax_idx],
        )
        ax.axhline(y=0.80, linestyle="--", color="gray", linewidth=1.0, label="F1 = 0.80 threshold")
        ax.set_xlabel("Severity", fontsize=10)
        ax.set_ylabel("Predictor F1 (± 95% CI)", fontsize=10)
        ax.set_title(type_labels.get(ptype, ptype), fontsize=11)
        ax.set_ylim(0.0, 1.05)
        ax.yaxis.grid(True, linestyle="--", alpha=0.5)
        ax.set_axisbelow(True)
        ax.legend(fontsize=9)

    fig.suptitle(
        "Figure 5.1 — Predictor F1 vs. Perturbation Severity\n"
        f"(n={N_REPS_DEFAULT} replications per condition; 95% CI shown)",
        fontsize=12, y=1.01,
    )
    fig.tight_layout()
    fig_dir.mkdir(parents=True, exist_ok=True)

    for ext in ("png", "pdf"):
        path = fig_dir / f"fig_5_1_f1_degradation.{ext}"
        kw = {"dpi": 150, "bbox_inches": "tight"} if ext == "png" else {"bbox_inches": "tight"}
        fig.savefig(path, **kw)
    plt.close(fig)
    logger.info("  [fig] Saved → fig_5_1_f1_degradation.png + .pdf")


def _make_figure_5_2(r2_result: dict, fig_dir: Path) -> None:
    """Figure 5.2 — R² scatter: predictor F1 vs. fulfillment-time improvement%."""
    if not _MPL_OK or not r2_result.get("x_vals"):
        logger.info("  [fig] R² data unavailable — skipping Figure 5.2")
        return

    x_vals = r2_result["x_vals"]
    y_vals = r2_result["y_vals"]
    slope  = r2_result["slope"]
    intercept = r2_result["intercept"]
    r2     = r2_result["r2"]

    fig, ax = plt.subplots(figsize=(7, 5))
    ax.scatter(x_vals, y_vals, color="#4C72B0", alpha=0.75, s=50, zorder=3)

    if _SCIPY_OK and len(x_vals) >= 3:
        x_line = np.linspace(min(x_vals) - 0.05, max(x_vals) + 0.05, 200)
        y_line = slope * x_line + intercept
        ax.plot(x_line, y_line, color="#C44E52", linewidth=2, label=f"R² = {r2:.3f}")

    ax.set_xlabel("Mean Predictor F1 (per condition)", fontsize=12)
    ax.set_ylabel("Mean Improvement% (DTWO vs. FCFS)", fontsize=12)
    ax.set_title(
        "Figure 5.2 — Predictor F1 vs. Fulfillment-Time Improvement\n"
        f"(n={r2_result.get('n', '?')} aggregated conditions; expected R² ≈ 0.81)",
        fontsize=11,
    )
    ax.legend(fontsize=11)
    ax.yaxis.grid(True, linestyle="--", alpha=0.5)
    ax.set_axisbelow(True)

    fig.tight_layout()
    fig_dir.mkdir(parents=True, exist_ok=True)

    for ext in ("png", "pdf"):
        path = fig_dir / f"fig_5_2_r2_scatter.{ext}"
        kw = {"dpi": 150, "bbox_inches": "tight"} if ext == "png" else {"bbox_inches": "tight"}
        fig.savefig(path, **kw)
    plt.close(fig)
    logger.info("  [fig] Saved → fig_5_2_r2_scatter.png + .pdf")


# ── main ──────────────────────────────────────────────────────────────────────

def main(n_reps: int = N_REPS_DEFAULT, baseline_reps: int = N_BASELINE_REPS) -> None:
    n_conditions = sum(len(v) for v in SEVERITY_LEVELS.values())
    n_total_sims = n_conditions * n_reps * 2 + baseline_reps  # FCFS + DTWO each

    print(f"\n{'='*70}")
    print(f"  RQ5 Simulation Fidelity — {len(PERTURBATION_TYPES)} perturbation types")
    print(f"  {n_conditions} severity levels × {n_reps} reps × 2 conditions = "
          f"{n_conditions * n_reps * 2} + {baseline_reps} baseline ≈ {n_total_sims} sims")
    print(f"  Layout: {_LAYOUT.n_aisles} aisles, {_LAYOUT.n_cross_aisles} cross-aisles, "
          f"{_LAYOUT.n_corridors} corridors")
    print(f"{'='*70}\n")

    t_start_total = time.perf_counter()

    # ── Build layout once ──────────────────────────────────────────────────
    G   = build_synthetic_graph(_LAYOUT)
    asm = make_synthetic_aisle_segment_map(_LAYOUT)
    aisle_x_mids, aisle_widths, cross_aisle_prox = _build_geometry_maps(G, _LAYOUT)

    # ── Phase 1: Baseline runs → train predictor ───────────────────────────
    predictor, hist_blocking_rates = _run_baseline_and_train_predictor(
        G, _LAYOUT, aisle_x_mids, aisle_widths, cross_aisle_prox, baseline_reps,
    )

    # ── Phase 2: Perturbed experiment runs ────────────────────────────────
    all_rows: list[dict] = []

    for type_idx, ptype in enumerate(PERTURBATION_TYPES):
        severities = SEVERITY_LEVELS[ptype]
        for sev_idx, severity in enumerate(severities):
            rep_rows = []
            for rep in range(n_reps):
                row = _run_one_condition(
                    perturbation_type=ptype,
                    severity=severity,
                    rep=rep,
                    type_idx=type_idx,
                    severity_idx=sev_idx,
                    G=G,
                    layout=_LAYOUT,
                    predictor=predictor,
                    historical_blocking_rates=hist_blocking_rates,
                    aisle_x_mids=aisle_x_mids,
                    aisle_widths=aisle_widths,
                    cross_aisle_prox=cross_aisle_prox,
                )
                rep_rows.append(row)

            # Progress report per (type, severity)
            valid_f1 = [r["predictor_f1"] for r in rep_rows if not math.isnan(r["predictor_f1"])]
            mean_f1  = _mean(valid_f1)
            mean_imp = _mean([r["pct_improvement"] for r in rep_rows])
            print(
                f"  [{ptype:22s}] sev={severity:.2f}: "
                f"F1={mean_f1:.3f}  improvement={mean_imp:+.1f}%  "
                f"[{n_reps}/{n_reps} reps]"
            )
            all_rows.extend(rep_rows)

    # ── Write CSV ──────────────────────────────────────────────────────────
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = OUTPUT_DIR / "rq5_fidelity_results.csv"
    fieldnames = [
        "perturbation_type", "severity", "rep", "seed", "n_picks",
        "n_obs_fcfs", "n_blocked_fcfs",
        "predictor_f1", "predictor_auc",
        "fulfillment_time_fcfs_s", "fulfillment_time_dtwo_s",
        "congestion_index_fcfs", "congestion_index_dtwo",
        "pct_improvement",
    ]
    with open(csv_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(all_rows)
    print(f"\n  [csv] Saved → {csv_path.name}  ({len(all_rows)} rows)")

    # ── R² analysis ────────────────────────────────────────────────────────
    r2_result = _compute_r2(all_rows)
    print(f"\n  [R²] predictor_f1 → pct_improvement: R²={r2_result.get('r2', 'nan')}, "
          f"p={r2_result.get('p', 'nan')}, n={r2_result.get('n', 0)}")

    # ── Stats markdown ─────────────────────────────────────────────────────
    stats_path = OUTPUT_DIR / "rq5_stats_summary.md"
    _write_stats_md(all_rows, r2_result, stats_path)

    # ── Figures ────────────────────────────────────────────────────────────
    fig_dir = OUTPUT_DIR / "figures"
    _make_figure_5_1(all_rows, fig_dir)
    _make_figure_5_2(r2_result, fig_dir)

    elapsed = time.perf_counter() - t_start_total
    print(f"\n{'='*70}")
    print(f"  RQ5 complete — {len(all_rows)} condition replications | "
          f"elapsed: {elapsed:.1f}s")
    print(f"{'='*70}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="RQ5 Simulation Fidelity Experiment")
    parser.add_argument("--reps", type=int, default=N_REPS_DEFAULT,
                        help=f"Replications per condition (default: {N_REPS_DEFAULT})")
    parser.add_argument("--baseline-reps", type=int, default=N_BASELINE_REPS,
                        help=f"Clean baseline reps for predictor training (default: {N_BASELINE_REPS})")
    args = parser.parse_args()
    main(n_reps=args.reps, baseline_reps=args.baseline_reps)
