"""
DTWO — β (balance_weight) Hyperparameter Grid Search (S12 v3)
=============================================================
Finds the sweet spot for the workload-balance penalty weight in
``form_congestion_aware_batches`` by evaluating a grid of candidate values
against the DTWO Joint condition (ml_predictive batching + congestion_aware
routing) on a merged super-wave of the top N picking waves.

Background
----------
``balance_weight`` (β) governs the composite batching objective:

    adjusted_savings = cw_savings
                       − λ × congestion_penalty
                       − β × CW_DISTANCE_SCALE_FACTOR × depot_distance_deviation

where depot_distance_deviation = |merged_mean_dist − μ_global| / μ_global.

Root-cause note (S12 v3)
-------------------------
Item-count and WA-count excess penalties are both algebraically zero in the
footwear dataset because all WAs have quantityToPick=1, making the WA-count
target equal to TROLLEY_CAPACITY (27).  The v3 penalty uses depot-distance
deviation instead, which targets the real cause of picker synchrony variance:
Clarke-Wright's tendency to cluster far-zone WAs into same-zone batches,
creating "slow far pickers" and "fast near pickers".

    FAR-FAR merge  → mean_dist >> μ_global  → high penalty
    FAR-NEAR merge → mean_dist ≈ μ_global   → near-zero penalty
    NEAR-NEAR merge→ mean_dist << μ_global  → moderate penalty

This steers CW towards mixed-zone batches without changing the call
interface — balance_weight is still normalised to [0, 1].

Candidate grid
--------------
Raw values represent effective penalty magnitudes in centimetres.
The meaningful range starts where the penalty begins to compete with
typical CW savings (200–2000 cm).  Higher candidates are included because
the depot-distance deviation penalty also competes with same-zone CW savings
of 800–1500 cm, requiring β_raw up to ~3000 cm:

    raw=300  cm  →  β_norm = 0.100   (mild steering)
    raw=600  cm  →  β_norm = 0.200   (moderate; blocks far-zone merges with
                                       savings < 600×deviation_frac)
    raw=1000 cm  →  β_norm = 0.333   (strong)
    raw=1500 cm  →  β_norm = 0.500   (blocks far-zone merges < 1500×dev)
    raw=2000 cm  →  β_norm = 0.667   (aggressive mixing)
    raw=2500 cm  →  β_norm = 0.833   (near-maximum)
    raw=3000 cm  →  β_norm = 1.000   (maximum)

β = 0.0 is always prepended as the no-balance baseline.

Sweet-spot criterion (S12 v3)
------------------------------
``labor_utilization`` is structurally bounded by the ratio of pure-pick time
to total-picker time.  With BASE_PICK_TIME=6s and typical CW-minimised travel,
this ratio is ≈0.44 and cannot reach 0.55 regardless of balance.

The correct criterion for a BALANCE hyperparameter is:

    best wave_balance_score improvement
    subject to fulfillment_time ≤ baseline × (1 + MAX_FT_DEGRADATION_FRAC)

The sweet spot is the β that maximises wave_balance_score among all candidates
that keep fulfillment_time within MAX_FT_DEGRADATION_FRAC of the β=0 baseline.

Usage (from project/codebase/):
    python -m scripts.tune_balance_weight [--waves N] [--reps N]

Defaults: --waves 50  --reps 5

Output:
    - Console table (Markdown-compatible)
    - CSV saved to output/results/tune_balance_weight.csv
"""
from __future__ import annotations

import argparse
import csv
import logging
import sys
import time
from collections import defaultdict
from pathlib import Path

import pandas as pd
from sqlalchemy import text

# ── Project root on sys.path ──────────────────────────────────────────────────
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agents.batching import CW_DISTANCE_SCALE_FACTOR, compute_aisle_features_snapshot
from config import MODEL_PATH, OUTPUT_DIR
from db.models import AisleSegment, StorageLocation, WaveAssignment
from db.session import SyncSessionLocal
from simulation.warehouse_graph import build_graph
from simulation.replication_runner import (
    ReplicationConfig,
    aggregate_metrics,
    run_replications,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(name)s  %(levelname)s  %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("dtwo.scripts.tune_balance_weight")

# ── Output path ───────────────────────────────────────────────────────────────
OUTPUT_CSV = OUTPUT_DIR / "tune_balance_weight.csv"

# ─────────────────────────────────────────────────────────────────────────────
# Search grid
# ─────────────────────────────────────────────────────────────────────────────
# Raw values represent intended effective penalty magnitudes in centimetres —
# matching the scale of Clarke-Wright savings and the old (pre-S12) formula.
# Dividing by CW_DISTANCE_SCALE_FACTOR converts to the normalised [0, 1]
# range required by the current balance_weight parameter.
BETA_RAW_CANDIDATES: list[float] = [300.0, 600.0, 1000.0, 1500.0, 2000.0, 2500.0, 3000.0]

# β = 0.0 is always tested first as the no-balance-correction baseline.
_BETA_NORM_GRID: list[float] = [0.0] + [
    raw / CW_DISTANCE_SCALE_FACTOR for raw in BETA_RAW_CANDIDATES
]

# Sweet-spot criterion (S12 v3):
# Maximise wave_balance_score subject to fulfillment_time ≤ baseline × (1 + this).
# 0.10 = accept up to 10% fulfillment-time degradation for better picker synchrony.
MAX_FT_DEGRADATION_FRAC: float = 0.10

# Fixed DTWO Joint condition parameters (unchanged from run_rq1_joint.py)
_DTWO_PENALTY_WEIGHT: float = 1.5      # congestion penalty weight (λ)
_ESTIMATED_WAIT_TIME_S: float = 3.0    # S12 routing hyperparameter

# Separator for console table
_SEP = "─" * 100


# ─────────────────────────────────────────────────────────────────────────────
# DB helpers  (mirror of run_rq1_joint.py — kept self-contained)
# ─────────────────────────────────────────────────────────────────────────────

def _load_top_n_waves(session, n: int) -> list[int]:
    """Return IDs of the N largest waves by WaveAssignment count."""
    rows = session.execute(
        text(
            "SELECT wave_id, COUNT(*) AS cnt "
            "FROM wave_assignments "
            "GROUP BY wave_id "
            "ORDER BY cnt DESC "
            f"LIMIT {n}"
        )
    ).fetchall()
    if not rows:
        raise RuntimeError(
            "No WaveAssignment rows found. Run scripts/ingest.py first."
        )
    wave_ids = [int(r[0]) for r in rows]
    logger.info(f"Selected {len(wave_ids)} waves: {wave_ids[:5]}{'…' if len(wave_ids) > 5 else ''}")
    return wave_ids


def _build_wave_maps(session, wave_ids: list[int]):
    pick_location_map: dict[int, dict[int, str]] = defaultdict(dict)
    operator_id_map:   dict[int, dict[int, int]] = defaultdict(dict)
    quantity_map:      dict[int, dict[int, int]] = defaultdict(dict)
    for wave_id in wave_ids:
        was = (
            session.query(WaveAssignment)
            .filter(WaveAssignment.wave_id == wave_id)
            .all()
        )
        for wa in was:
            loc_code = wa.location.original_location if wa.location else None
            if loc_code:
                pick_location_map[wave_id][wa.id] = loc_code
            quantity_map[wave_id][wa.id] = wa.quantity_to_pick
            op_id = 1
            if wa.wave and wa.wave.operator_id is not None:
                op_id = wa.wave.operator_id
            operator_id_map[wave_id][wa.id] = op_id
    return dict(pick_location_map), dict(operator_id_map), dict(quantity_map)


def _build_aisle_segment_map(session) -> dict[str, int]:
    segments = session.query(AisleSegment).all()
    return {seg.label: seg.id for seg in segments}


def _build_location_aisle_map(session) -> dict[str, str]:
    locs = session.query(StorageLocation).all()
    return {
        loc.original_location: loc.original_location.rsplit("-", 1)[0]
        for loc in locs
    }


def _build_aisle_features_map(
    session,
    wave_ids: list[int],
    aisle_segment_map: dict[str, int],
    location_aisle_map: dict[str, str],
) -> tuple[dict[int, dict], dict[str, tuple[float, float]]]:
    from agents.feature_engineering import LC_X, CC_X, RC_X

    rows = session.execute(
        text(
            "SELECT a.label, "
            "       AVG(CASE WHEN cl.was_blocked THEN 1.0 ELSE 0.0 END) AS rate "
            "FROM congestion_logs cl "
            "JOIN aisle_segments a ON cl.aisle_segment_id = a.id "
            "GROUP BY a.label"
        )
    ).fetchall()
    historical_blocking_rates: dict[str, float] = {
        str(r[0]): float(r[1]) for r in rows
    }

    sku_rows = session.execute(
        text(
            "SELECT sl.original_location, COUNT(DISTINCT ol.product_id) AS cnt "
            "FROM pick_events pe "
            "JOIN wave_assignments wa ON pe.wave_assignment_id = wa.id "
            "JOIN order_lines ol ON wa.order_line_id = ol.id "
            "JOIN storage_locations sl ON wa.location_id = sl.id "
            "GROUP BY sl.original_location"
        )
    ).fetchall()
    loc_rows = session.execute(
        text("SELECT original_location FROM storage_locations")
    ).fetchall()

    def _aisle(loc: str) -> str:
        return loc.rsplit("-", 1)[0] if "-" in loc else loc

    products_per_aisle: dict[str, float] = defaultdict(float)
    locs_per_aisle:     dict[str, int]   = defaultdict(int)
    for r in sku_rows:
        products_per_aisle[_aisle(str(r[0]))] += float(r[1])
    for r in loc_rows:
        locs_per_aisle[_aisle(str(r[0]))] += 1

    sku_densities: dict[str, float] = {
        aisle: (
            products_per_aisle.get(aisle, 0.0) / locs_per_aisle[aisle]
            if locs_per_aisle.get(aisle, 0) > 0 else 0.0
        )
        for aisle in set(products_per_aisle) | set(locs_per_aisle)
    }

    segments = session.query(AisleSegment).all()
    cross_aisle_proximities: dict[str, float] = {}
    aisle_geometry: dict[str, tuple[float, float]] = {}
    for seg in segments:
        x_mid = (seg.x_start_cm + seg.x_end_cm) / 2.0
        aisle_width = abs(seg.x_end_cm - seg.x_start_cm)
        cross_aisle_proximities[seg.label] = min(
            abs(x_mid - LC_X),
            abs(x_mid - CC_X),
            abs(x_mid - RC_X),
        )
        aisle_geometry[seg.label] = (x_mid, max(aisle_width, 1.0))

    aisle_features_map: dict[int, dict] = {}
    for wave_id in wave_ids:
        was = (
            session.query(WaveAssignment)
            .filter(WaveAssignment.wave_id == wave_id)
            .all()
        )
        aisle_features_map[wave_id] = compute_aisle_features_snapshot(
            wave_assignments=was,
            aisle_segment_map=aisle_segment_map,
            historical_blocking_rates=historical_blocking_rates,
            sku_densities=sku_densities,
            cross_aisle_proximities=cross_aisle_proximities,
            time_since_release_s=0.0,
            location_aisle_map=location_aisle_map,
        )

    logger.info(f"AisleFeatures snapshots built for {len(aisle_features_map)} waves")
    return aisle_features_map, aisle_geometry


# ─────────────────────────────────────────────────────────────────────────────
# Output helpers
# ─────────────────────────────────────────────────────────────────────────────

def _print_table(df: pd.DataFrame) -> None:
    """Print a fixed-width console table with sweet-spot annotation."""
    print()
    print(f"  β Grid Search Results — DTWO Joint Condition  (S12 v3 — depot-distance deviation penalty)")
    print(f"  Sweet spot: best wave_balance_score with fulfillment_time ≤ baseline × {1 + MAX_FT_DEGRADATION_FRAC:.2f}")
    print("  " + _SEP)
    print(
        f"  {'β (raw cm)':>10}  │  {'β (norm)':>8}  │  "
        f"{'Fulfill. (s)':>14}  │  {'Travel (cm)':>14}  │  "
        f"{'Wave Bal.':>9}  │  {'Δ Bal.':>7}  │  Note"
    )
    print(
        "  " + "─" * 10 + "──┼──" + "─" * 8 + "──┼──"
        + "─" * 14 + "──┼──" + "─" * 14 + "──┼──"
        + "─" * 9 + "──┼──" + "─" * 7 + "──┼──" + "─" * 15
    )

    # baseline wave_balance_score for delta column
    baseline_rows = df[df["beta_raw"] < 1e-9]
    baseline_wbs  = baseline_rows["wave_balance_score_mean"].iloc[0] if not baseline_rows.empty else float("nan")

    for _, row in df.iterrows():
        raw_str  = f"{row['beta_raw']:>10.0f}" if row["beta_raw"] > 0 else f"{'0 (base)':>10}"
        norm_str = f"{row['beta_norm']:>8.4f}"
        ft_str   = f"{row['fulfillment_time_s_mean']:>8.1f} ± {row['fulfillment_time_s_std']:>4.1f}"
        tt_str   = f"{row['total_travel_cm_mean']:>8.0f} ± {row['total_travel_cm_std']:>4.0f}"
        wb_str   = f"{row['wave_balance_score_mean']:>9.4f}"
        d_wbs    = row["wave_balance_score_mean"] - baseline_wbs
        dw_str   = f"{d_wbs:>+7.4f}" if not (d_wbs != d_wbs) else f"{'—':>7}"
        note     = row["note"]

        print(
            f"  {raw_str}  │  {norm_str}  │  "
            f"{ft_str:>14}  │  {tt_str:>14}  │  "
            f"{wb_str}  │  {dw_str}  │  {note}"
        )

    print("  " + _SEP)
    print()

    sweet_rows = df[df["is_sweet_spot"]]
    if not sweet_rows.empty:
        best = sweet_rows.iloc[0]
        d_wbs_best = best["wave_balance_score_mean"] - baseline_wbs
        d_ft_pct   = (best["fulfillment_time_s_mean"] / baseline_wbs - 1) * 100 if baseline_wbs > 0 else 0
        print(
            f"  ★  Sweet spot: β_raw={best['beta_raw']:.0f} cm  "
            f"(β_norm={best['beta_norm']:.4f})  →  "
            f"wave_balance={best['wave_balance_score_mean']:.4f}  "
            f"(Δ={d_wbs_best:+.4f})  "
            f"| fulfillment={best['fulfillment_time_s_mean']:.1f} s"
        )
    else:
        print(
            f"  ✗  No candidate improved wave_balance_score within the "
            f"{MAX_FT_DEGRADATION_FRAC*100:.0f}% fulfillment-time budget.  "
            f"All β values produced identical batch compositions — "
            f"check that the depot-distance penalty is non-zero in logs."
        )
    print()


def _save_csv(df: pd.DataFrame) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUTPUT_CSV, index=False)
    logger.info(f"Grid-search results saved to {OUTPUT_CSV}")


# ─────────────────────────────────────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────────────────────────────────────

def main(n_waves: int = 50, n_reps: int = 5) -> None:
    t_total_start = time.perf_counter()

    print()
    print("  ╔═══════════════════════════════════════════════════════════════╗")
    print("  ║   DTWO — β (balance_weight) Hyperparameter Grid Search (S12)  ║")
    print("  ╚═══════════════════════════════════════════════════════════════╝")
    print()
    print(f"  Penalty: depot-distance deviation  (S12 v3)")
    print(f"  Candidates (raw cm): {BETA_RAW_CANDIDATES}")
    print(
        f"  Normalised [÷ {CW_DISTANCE_SCALE_FACTOR:.0f}]: "
        f"{[round(b / CW_DISTANCE_SCALE_FACTOR, 4) for b in BETA_RAW_CANDIDATES]}"
    )
    print(f"  + β=0.0 baseline prepended")
    print(f"  Waves: {n_waves}  |  Replications per candidate: {n_reps}")
    print(f"  Sweet-spot: best wave_balance_score with FT ≤ baseline × {1 + MAX_FT_DEGRADATION_FRAC:.2f}")
    print()

    with SyncSessionLocal() as session:

        # ── Step 1: Load wave data ─────────────────────────────────────────────
        logger.info(f"Loading top {n_waves} waves …")
        wave_ids = _load_top_n_waves(session, n_waves)

        # ── Step 2: Warehouse graph ────────────────────────────────────────────
        logger.info("Building warehouse graph …")
        G = build_graph(session)

        # ── Step 3: Pick maps ─────────────────────────────────────────────────
        logger.info("Building pick_location_map, operator_id_map, quantity_map …")
        pick_location_map, operator_id_map, quantity_map = _build_wave_maps(
            session, wave_ids
        )

        logger.info("Building aisle_segment_map and location_aisle_map …")
        aisle_segment_map  = _build_aisle_segment_map(session)
        location_aisle_map = _build_location_aisle_map(session)

        # ── Step 4: AisleFeatures snapshots ───────────────────────────────────
        logger.info("Computing AisleFeatures snapshots …")
        aisle_features_map, aisle_geometry = _build_aisle_features_map(
            session, wave_ids, aisle_segment_map, location_aisle_map
        )

        # ── Step 5: Predictor check ────────────────────────────────────────────
        if not MODEL_PATH.exists():
            raise FileNotFoundError(
                f"GBT predictor not found at {MODEL_PATH}. "
                "Run scripts/train_predictor.py first."
            )
        logger.info(f"GBT predictor at {MODEL_PATH} ✓")

        # ── Step 6: Build super-wave (all N waves merged → single super-wave) ─
        # Mirrors the S11 super-wave approach in run_rq1_joint.py to guarantee
        # sufficient picker density for congestion events (≥ 15–20 concurrent
        # pickers across 17 aisles).
        SUPER_WAVE_ID = -999
        _merged_pick: dict[int, str] = {}
        _merged_op:   dict[int, int] = {}
        _merged_qty:  dict[int, int] = {}
        for _wid in wave_ids:
            _merged_pick.update(pick_location_map.get(_wid, {}))
            _merged_op.update(operator_id_map.get(_wid, {}))
            _merged_qty.update(quantity_map.get(_wid, {}))

        # Use the largest wave's AisleFeatures as the super-wave snapshot.
        _merged_aisle_feats = aisle_features_map.get(wave_ids[0], {})

        wave_ids_sw          = [SUPER_WAVE_ID]
        pick_location_map_sw = {SUPER_WAVE_ID: _merged_pick}
        operator_id_map_sw   = {SUPER_WAVE_ID: _merged_op}
        quantity_map_sw      = {SUPER_WAVE_ID: _merged_qty}
        aisle_features_map_sw = {SUPER_WAVE_ID: _merged_aisle_feats}

        n_merged = len(_merged_pick)
        expected_pickers = n_merged // 27 + 1
        logger.info(
            f"Super-wave: {n_merged} WAs from {n_waves} waves "
            f"→ ~{expected_pickers} concurrent pickers"
        )

        # ── Step 7: Grid search ───────────────────────────────────────────────
        rows: list[dict] = []

        total_candidates = len(_BETA_NORM_GRID)
        for idx, beta_norm in enumerate(_BETA_NORM_GRID):
            beta_raw = beta_norm * CW_DISTANCE_SCALE_FACTOR  # display only

            logger.info(
                f"[{idx + 1}/{total_candidates}] "
                f"β_raw={beta_raw:.0f} cm  β_norm={beta_norm:.4f} …"
            )
            t_cand_start = time.perf_counter()

            config = ReplicationConfig(
                rq_tag="tune",
                condition_label=f"dtwo_joint_b{beta_raw:.0f}",
                batching_algo="ml_predictive",
                routing_algo="congestion_aware",
                wave_release_strategy="simultaneous",
                congestion_penalty_weight=_DTWO_PENALTY_WEIGHT,
                estimated_wait_time_s=_ESTIMATED_WAIT_TIME_S,
                balance_weight=beta_norm,           # normalised [0, 1]
                dataset="footwear",
                n_replications=n_reps,
                random_seed_base=1000,
            )

            results = run_replications(
                config=config,
                wave_ids=wave_ids_sw,
                session=session,
                G=G,
                aisle_segment_map=aisle_segment_map,
                pick_location_map=pick_location_map_sw,
                operator_id_map=operator_id_map_sw,
                quantity_map=quantity_map_sw,
                predictor_path=MODEL_PATH,
                aisle_features_map=aisle_features_map_sw,
                location_aisle_map=location_aisle_map,
                aisle_geometry=aisle_geometry,
            )

            summary = aggregate_metrics(results)
            t_cand = time.perf_counter() - t_cand_start

            def _mean(key: str) -> float:
                return summary.get(key, {}).get("mean", float("nan"))

            def _std(key: str) -> float:
                return summary.get(key, {}).get("std", float("nan"))

            rows.append({
                "beta_raw":                    beta_raw,
                "beta_norm":                   beta_norm,
                "fulfillment_time_s_mean":     _mean("fulfillment_time_s"),
                "fulfillment_time_s_std":      _std("fulfillment_time_s"),
                "total_travel_cm_mean":        _mean("total_travel_cm"),
                "total_travel_cm_std":         _std("total_travel_cm"),
                "labor_utilization_mean":      _mean("labor_utilization"),
                "labor_utilization_std":       _std("labor_utilization"),
                "congestion_index_mean":       _mean("congestion_index"),
                "wave_balance_score_mean":     _mean("wave_balance_score"),
                "n_reps":                      n_reps,
            })

            logger.info(
                f"  → fulfillment={_mean('fulfillment_time_s'):.1f} s  "
                f"travel={_mean('total_travel_cm'):.0f} cm  "
                f"util={_mean('labor_utilization'):.3f}  "
                f"({t_cand:.1f}s wall-clock)"
            )

    # ── Step 8: Identify sweet spot (S12 v3 criterion) ───────────────────────
    df = pd.DataFrame(rows)

    df["is_sweet_spot"] = False
    df["note"] = ""

    # Mark the β=0.0 baseline row first; capture baseline FT for budget check
    baseline_mask = df["beta_raw"] < 1e-9
    df.loc[baseline_mask, "note"] = "⚠ BASELINE (no balance)"
    baseline_rows = df[baseline_mask]
    baseline_ft   = (
        baseline_rows["fulfillment_time_s_mean"].iloc[0]
        if not baseline_rows.empty else float("inf")
    )
    ft_budget = baseline_ft * (1.0 + MAX_FT_DEGRADATION_FRAC)

    # Sweet spot: among non-baseline candidates within FT budget,
    # pick the one with the highest wave_balance_score improvement.
    non_base = df[~baseline_mask].copy()
    eligible  = non_base[non_base["fulfillment_time_s_mean"] <= ft_budget]

    if not eligible.empty:
        sweet_idx = eligible["wave_balance_score_mean"].idxmax()
        df.at[sweet_idx, "is_sweet_spot"] = True
        df.at[sweet_idx, "note"] = "★ SWEET SPOT"

    # Annotate non-baseline rows that exceed the FT budget
    for i, row in df.iterrows():
        if (not row["is_sweet_spot"]
                and "BASELINE" not in str(row["note"])
                and row["fulfillment_time_s_mean"] > ft_budget):
            df.at[i, "note"] = "✗ FT > budget"

    # ── Step 9: Print table and save CSV ──────────────────────────────────────
    _print_table(df)
    _save_csv(df)

    t_total = time.perf_counter() - t_total_start
    logger.info(
        f"Grid search complete: {total_candidates} candidates × {n_reps} reps "
        f"in {t_total:.1f}s total wall-clock."
    )


# ─────────────────────────────────────────────────────────────────────────────
# CLI entry point
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="β (balance_weight) hyperparameter grid search for DTWO Joint condition."
    )
    parser.add_argument(
        "--waves", type=int, default=50,
        help="Number of top waves to merge into the super-wave (default: 50).",
    )
    parser.add_argument(
        "--reps", type=int, default=5,
        help="Replications per β candidate (default: 5 for speed; use 20+ for publication).",
    )
    args = parser.parse_args()
    main(n_waves=args.waves, n_reps=args.reps)
