"""
DTWO Replication Runner — S09 Update
======================================
Multi-replication experiment infrastructure for all RQ experiments.

Provides:
  ReplicationConfig  — dataclass specifying one experiment condition
  run_replications() — runs N simulations, persists metrics, returns results
  aggregate_metrics() — summarises replication results with 95% CI

S09 changes:
  - Bug 1 fixed: _WA proxy now uses real quantity_to_pick from quantity_map
  - Bug 2 fixed: all 4 batching conditions properly dispatched
  - ReplicationConfig gains edge_inflation_factor field (default 3.0)
  - run_replications() gains: quantity_map, predictor_path,
    aisle_features_map, location_aisle_map parameters
  - Predictor loaded once per run_replications() call (not per replication)
  - aisle_block_probs derived per wave from predictor + aisle_features_map

Design:
  - Each replication seeds Python random and numpy independently
  - Commits after each replication (no single large transaction)
  - Logs progress per replication for monitoring long runs
  - aggregate_metrics() uses scipy.stats.t.interval for 95% CI

Usage (S09 / S10 interface):
    config = ReplicationConfig(
        rq_tag="RQ2",
        condition_label="ml_predictive",
        batching_algo="ml_predictive",
        routing_algo="congestion_aware",
        wave_release_strategy="fixed_10min",
        congestion_penalty_weight=0.5,
        edge_inflation_factor=3.0,
        dataset="footwear",
        n_replications=50,
        random_seed_base=1000,
    )
    results = run_replications(
        config=config,
        wave_ids=wave_ids,
        session=session,
        G=G,
        aisle_segment_map=aisle_segment_map,
        pick_location_map=pick_location_map,
        operator_id_map=operator_id_map,
        quantity_map=quantity_map,
        # nav_csv_path deprecated (S12) — nav_waypoints now in DB
        predictor_path=Path("data/models/gbt_predictor.pkl"),
        aisle_features_map=aisle_features_map,
        location_aisle_map=location_aisle_map,
    )
    summary = aggregate_metrics(results)
"""
from __future__ import annotations

import logging
import random
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    import networkx as nx
    from sqlalchemy.orm import Session

logger = logging.getLogger("dtwo.simulation.replication_runner")


# ──────────────────────────────────────────────────────────────────────────────
# ReplicationConfig — one experiment condition
# ──────────────────────────────────────────────────────────────────────────────

@dataclass
class ReplicationConfig:
    """
    Configuration for one experiment condition.

    Fields
    ------
    rq_tag : str
        Research question tag, e.g. "RQ1", "RQ2a", "RQ2b".
    condition_label : str
        Human-readable condition name: "joint", "sequential", "ml-predictive",
        "no-awareness", "static-penalty", "post-hoc", etc.
    batching_algo : str
        Batching algorithm identifier: "fcfs" | "seed".
    routing_algo : str
        Routing algorithm identifier: "s_shape" | "largest_gap".
    wave_release_strategy : str
        Wave release strategy: "fixed_10min" | "fixed_20min" | "adaptive".
    congestion_penalty_weight : float
        Congestion penalty weight in batching objective.
        0.0 = no congestion awareness; 1.0 = full penalty weight.
    dataset : str
        Dataset identifier: "footwear" | "mixed_pallet_boxes".
    n_replications : int
        Number of simulation replications (default: 50).
    random_seed_base : int
        Base seed; replication i uses seed = random_seed_base + i.
    """
    rq_tag:                   str
    condition_label:           str
    batching_algo:             str       # "fcfs" | "static_penalty" | "posthoc_penalty" | "ml_predictive"
    routing_algo:              str       # "s_shape" | "largest_gap" | "congestion_aware"
    wave_release_strategy:     str
    congestion_penalty_weight: float     # used by batching objective; NOT by routing (S12)
    dataset:                   str
    estimated_wait_time_s:     float = 3.0   # S12: tunable blocking-delay hyperparameter (seconds)
    balance_weight:            float = 0.0   # S12: β — workload-balance penalty weight (0 = off)
    n_replications:            int   = 50
    random_seed_base:          int   = 1000


# ──────────────────────────────────────────────────────────────────────────────
# run_replications
# ──────────────────────────────────────────────────────────────────────────────

def run_replications(
    config: ReplicationConfig,
    wave_ids: list[int],
    session: "Session",
    G: "nx.Graph",
    aisle_segment_map: dict[str, int],
    pick_location_map: dict[int, dict[int, str]],
    operator_id_map: dict[int, dict[int, int]],
    quantity_map: dict[int, dict[int, int]],                           # S09 NEW: wave_id → {wa_id: quantity_to_pick}
    nav_csv_path: "Path | None" = None,                               # S12: deprecated — nav_waypoints now in DB; kept for backward compat
    predictor_path: "Path | None" = None,                              # S09 NEW: path to gbt_predictor.pkl
    aisle_features_map: "dict[int, dict[str, object]] | None" = None, # S09 NEW: wave_id → aisle_label → AisleFeatures
    location_aisle_map: "dict[str, str] | None" = None,               # S09 NEW: original_location → aisle_label
    aisle_geometry: "dict[str, tuple[float, float]] | None" = None,   # S12: aisle_label → (x_mid_cm, aisle_width_cm)
) -> list[dict]:
    """
    Run n_replications simulations of the given condition.

    Parameters
    ----------
    config : ReplicationConfig
        Experiment condition specification.
    wave_ids : list[int]
        Wave IDs to sample from (cycling: rep i uses wave_ids[i % len(wave_ids)]).
    session : Session
        SQLAlchemy sync session (committed after each replication).
    G : nx.Graph
        Pre-built warehouse layout graph.
    aisle_segment_map : dict[str, int]
        Maps aisle_label → aisle_segment_id (from aisle_segments table).
    pick_location_map : dict[int, dict[int, str]]
        Maps wave_id → {wa_id: original_location}.
    operator_id_map : dict[int, dict[int, int]]
        Maps wave_id → {wa_id: operator_id}.
    quantity_map : dict[int, dict[int, int]]   [S09]
        Maps wave_id → {wa_id: quantity_to_pick}.  Used to build accurate
        _WA proxy objects so batching conditions (b)–(d) see real quantities.
    nav_csv_path : Path | None
        Deprecated (S12) — nav_waypoints are now loaded from DB by build_graph().
        Kept as optional parameter for backward compatibility; ignored at runtime.
    predictor_path : Path | None   [S09]
        Path to gbt_predictor.pkl.  Loaded once per call (not per replication).
        Required for batching_algo in {"posthoc_penalty", "ml_predictive"}.
        Ignored for "fcfs" and "static_penalty".
    aisle_features_map : dict[int, dict[str, AisleFeatures]] | None   [S09]
        Maps wave_id → aisle_label → AisleFeatures snapshot.
        Required for all congestion-aware batching conditions.
    location_aisle_map : dict[str, str] | None   [S09]
        Maps original_location → aisle_label.
        Passed through to all batching functions that accept it.

    Returns
    -------
    list[dict]
        One metric dict per replication (7 primary metrics + replication metadata).
        Each dict has keys:
          replication_index, wave_id, random_seed,
          fulfillment_time_s, total_travel_cm, total_blocks,
          congestion_index, labor_utilization,
          throughput_lines_per_min, wave_balance_score.
    """
    from db.models import SimulationRun, SimulationMetric
    from agents.batching import (
        form_fcfs_batches,
        form_static_penalty_batches,
        form_posthoc_penalty_batches,
        form_congestion_aware_batches,
    )
    from simulation.warehouse_env import run_wave_simulation

    if not wave_ids:
        raise ValueError("wave_ids must not be empty")

    # ── S09: Load predictor once per run_replications() call ─────────────────
    # Loading gbt_predictor.pkl via joblib takes ~20–50 ms.
    # Loading 50× per experiment is wasteful — cache it here in function scope.
    predictor = None
    if predictor_path is not None and Path(predictor_path).exists():
        from agents.congestion_predictor import CongestionPredictor
        predictor = CongestionPredictor(model_path=Path(predictor_path))
        logger.info(f"GBT predictor loaded from {predictor_path}")

    all_results: list[dict] = []

    for i in range(config.n_replications):
        seed      = config.random_seed_base + i
        wave_id   = wave_ids[i % len(wave_ids)]
        wave_pick_map = pick_location_map.get(wave_id, {})
        wave_op_map   = operator_id_map.get(wave_id, {})

        # Seed Python random and numpy for reproducibility
        random.seed(seed)
        np.random.seed(seed)

        # ── Create SimulationRun record ──────────────────────
        sim_run = SimulationRun(
            run_uuid=str(uuid.uuid4()),
            rq_tag=config.rq_tag,
            condition_label=config.condition_label,
            batching_algo=config.batching_algo,
            routing_algo=config.routing_algo,
            wave_release_strategy=config.wave_release_strategy,
            congestion_penalty_weight=config.congestion_penalty_weight,
            dataset=config.dataset,
            replication_index=i + 1,
            random_seed=seed,
            status="running",
        )
        session.add(sim_run)
        session.flush()  # get sim_run.id

        # ── S09 Bug 1 fix: Build _WA proxies with real quantity_to_pick ──────
        # quantity_map[wave_id] → {wa_id: quantity_to_pick}
        # Using a lightweight proxy to avoid DB re-query.
        wave_qty_map = quantity_map.get(wave_id, {})
        wa_ids       = list(wave_pick_map.keys())

        class _WA:
            """
            Minimal WaveAssignment proxy for batching functions.
            S09 fix: quantity_to_pick loaded from quantity_map (real values),
            not hardcoded to 1.  original_location needed for aisle derivation
            in congestion-aware batching conditions (b)–(d).
            """
            def __init__(self, wa_id: int, qty: int, original_location: str) -> None:
                self.id = wa_id
                self.quantity_to_pick = qty
                self.original_location = original_location   # for aisle derivation

        proxy_was = [
            _WA(
                wa_id=wa_id,
                qty=wave_qty_map.get(wa_id, 1),              # real qty; fallback=1
                original_location=wave_pick_map.get(wa_id, ""),
            )
            for wa_id in wa_ids
        ]

        # ── S09 Bug 2 fix: Wire all 4 batching conditions ────────────────────
        # Get per-wave aisle features snapshot (needed for conditions b–d)
        wave_aisle_features = (
            aisle_features_map.get(wave_id, {}) if aisle_features_map else {}
        )

        if config.balance_weight == 0.0 and config.batching_algo != "fcfs":
            logger.warning(
                f"Replication {i+1}: running batching_algo='{config.batching_algo}' "
                "with balance_weight=0.0. The workload balance penalty is "
                "disabled. Set a non-zero balance_weight in ReplicationConfig "
                "to enable it."
            )

        if config.batching_algo == "fcfs":
            batches = form_fcfs_batches(proxy_was)

        elif config.batching_algo == "static_penalty":
            batches = form_static_penalty_batches(
                wave_assignments=proxy_was,
                aisle_features=wave_aisle_features,
                penalty_weight=config.congestion_penalty_weight,
                location_aisle_map=location_aisle_map,
                balance_weight=config.balance_weight,
            )

        elif config.batching_algo == "posthoc_penalty":
            if predictor is None:
                logger.warning(
                    "posthoc_penalty requires a predictor; predictor_path not "
                    "provided or file not found — falling back to FCFS"
                )
                batches = form_fcfs_batches(proxy_was)
            else:
                batches = form_posthoc_penalty_batches(
                    wave_assignments=proxy_was,
                    predictor=predictor,
                    aisle_features=wave_aisle_features,
                    location_aisle_map=location_aisle_map,
                    balance_weight=config.balance_weight,
                )

        elif config.batching_algo == "ml_predictive":
            if predictor is None:
                logger.warning(
                    "ml_predictive requires a predictor; predictor_path not "
                    "provided or file not found — falling back to FCFS"
                )
                batches = form_fcfs_batches(proxy_was)
            else:
                batches = form_congestion_aware_batches(
                    wave_assignments=proxy_was,
                    predictor=predictor,
                    aisle_features=wave_aisle_features,
                    G=G,
                    penalty_weight=config.congestion_penalty_weight,
                    location_aisle_map=location_aisle_map,
                    balance_weight=config.balance_weight,
                )

        else:
            logger.warning(
                f"Unknown batching_algo='{config.batching_algo}'; "
                "falling back to fcfs"
            )
            batches = form_fcfs_batches(proxy_was)

        # ── S12: Build static_feature_dicts for dynamic re-routing ───────────
        # For "congestion_aware" routing, pre-compute the AisleFeatures.to_dict()
        # snapshots once per wave.  The three dynamic fields (time_since_release_s,
        # occupancy, active_pickers_radius) are overwritten inside picker_process
        # at every routing decision point using the live simulation state.
        # This replaces the S11 single static aisle_block_probs computation.
        static_feature_dicts: "dict[str, dict[str, float]] | None" = None
        if config.routing_algo == "congestion_aware" and wave_aisle_features:
            static_feature_dicts = {
                aisle_label: af.to_dict()
                for aisle_label, af in wave_aisle_features.items()
            }

        # ── Run simulation ────────────────────────────────────
        # S12: predictor and static_feature_dicts replace the old
        # aisle_block_probs / congestion_penalty_weight / edge_inflation_factor
        # parameters.  Dynamic routing is dispatched inside picker_process.
        metrics = run_wave_simulation(
            wave_id=wave_id,
            simulation_run_id=sim_run.id,
            session=session,
            G=G,
            batches=batches,
            pick_location_map=wave_pick_map,
            aisle_segment_map=aisle_segment_map,
            operator_id_map=wave_op_map,
            routing_strategy=config.routing_algo,
            estimated_wait_time_s=config.estimated_wait_time_s,
            predictor=predictor if config.routing_algo == "congestion_aware" else None,
            static_feature_dicts=static_feature_dicts,
            aisle_geometry=aisle_geometry,
        )

        # ── Persist SimulationMetric rows (6 primary metrics) ─
        metric_rows = [
            SimulationMetric(
                run_id=sim_run.id,
                metric_name="fulfillment_time",
                value=metrics["fulfillment_time_s"],
                unit="seconds",
            ),
            SimulationMetric(
                run_id=sim_run.id,
                metric_name="travel_distance",
                value=metrics["total_travel_cm"],
                unit="cm",
            ),
            SimulationMetric(
                run_id=sim_run.id,
                metric_name="congestion_index",
                value=metrics["congestion_index"],
                unit="fraction",
            ),
            SimulationMetric(
                run_id=sim_run.id,
                metric_name="labor_utilization",
                value=metrics["labor_utilization"],
                unit="fraction",
            ),
            SimulationMetric(
                run_id=sim_run.id,
                metric_name="throughput",
                value=metrics["throughput_lines_per_min"],
                unit="lines_per_min",
            ),
            SimulationMetric(
                run_id=sim_run.id,
                metric_name="wave_balance_score",
                value=metrics["wave_balance_score"],
                unit="fraction",
            ),
        ]
        session.add_all(metric_rows)

        # ── Mark run complete and commit ──────────────────────
        sim_run.status = "completed"
        session.commit()

        # Build result record
        result = {
            "replication_index":        i + 1,
            "wave_id":                  wave_id,
            "random_seed":              seed,
            **metrics,
        }
        all_results.append(result)

        logger.info(
            f"Replication {i + 1}/{config.n_replications} complete — "
            f"metrics: fulfillment={metrics['fulfillment_time_s']:.1f}s "
            f"congestion={metrics['congestion_index']:.3f} "
            f"labor={metrics['labor_utilization']:.3f} "
            f"balance={metrics['wave_balance_score']:.3f}"
        )

    logger.info(
        f"{config.n_replications} replications complete for "
        f"{config.rq_tag}/{config.condition_label}"
    )
    return all_results


# ──────────────────────────────────────────────────────────────────────────────
# aggregate_metrics
# ──────────────────────────────────────────────────────────────────────────────

def aggregate_metrics(
    results: list[dict],
) -> dict[str, dict[str, float]]:
    """
    Aggregate replication results into summary statistics.

    For each numeric metric key found across all result dicts, computes:
        mean, std, median, ci95_low, ci95_high

    95% CI uses scipy.stats.t.interval (Student-t, df = n-1).
    Non-numeric and metadata keys (replication_index, wave_id, random_seed)
    are excluded from aggregation.

    Parameters
    ----------
    results : list[dict]
        Output of run_replications() — one dict per replication.

    Returns
    -------
    dict[str, dict[str, float]]
        Keyed by metric name → {mean, std, median, ci95_low, ci95_high}.
    """
    from scipy.stats import t as t_dist

    if not results:
        return {}

    # Identify numeric metric keys (exclude metadata)
    _exclude = {"replication_index", "wave_id", "random_seed"}
    metric_keys = [
        k for k in results[0].keys()
        if k not in _exclude and isinstance(results[0][k], (int, float))
    ]

    summary: dict[str, dict[str, float]] = {}

    for key in metric_keys:
        values = [r[key] for r in results if key in r]
        n      = len(values)

        if n == 0:
            continue

        arr    = np.array(values, dtype=float)
        mean_v = float(np.mean(arr))
        std_v  = float(np.std(arr, ddof=1)) if n > 1 else 0.0
        med_v  = float(np.median(arr))

        if n > 1:
            # 95% CI via Student-t distribution (two-sided, alpha=0.05)
            ci_low, ci_high = t_dist.interval(
                confidence=0.95,
                df=n - 1,
                loc=mean_v,
                scale=std_v / np.sqrt(n),
            )
        else:
            ci_low = ci_high = mean_v

        summary[key] = {
            "mean":     mean_v,
            "std":      std_v,
            "median":   med_v,
            "ci95_low": float(ci_low),
            "ci95_high":float(ci_high),
            "n":        float(n),
        }

    return summary
