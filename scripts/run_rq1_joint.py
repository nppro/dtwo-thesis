"""
DTWO — RQ1 Joint vs. Sequential Optimization (S10)
====================================================
Compares three fulfilment strategies to answer:

  RQ1: Does joint optimization of batching AND congestion-aware routing
       produce statistically significant improvements over sequential
       (batch-then-route) and FCFS approaches?

Three conditions:

  (a) FCFS baseline — no optimization at all
  (b) Sequential    — ML batching, naive S-shape routing (not co-optimised)
  (c) DTWO joint    — ML batching + congestion-aware routing (PRIMARY CONTRIBUTION)

Usage (from project/codebase/):
    python -m scripts.run_rq1_joint [--waves N] [--reps N]

Defaults: --waves 10  --reps 50

Statistical tests:
  - Wilcoxon signed-rank test (condition a vs c) on fulfillment_time_s
  - Cliff's delta: effect size = P(c<a) − P(c>a)

Output:
  - Formatted results table printed to stdout
  - Full replication-level results saved to output/results/rq1_joint.csv

CSV columns:
    rq_tag, condition, replication_index, wave_id, random_seed,
    fulfillment_time_s, total_travel_cm, total_blocks,
    congestion_index, labor_utilization, throughput_lines_per_min,
    wave_balance_score

Execution budget:
    3 conditions × 10 waves × 50 reps = 1,500 simulation runs.
    Target: < 25 minutes wall-clock on a single CPU core.
"""
from __future__ import annotations

import argparse
import csv
import logging
import sys
import time
from collections import defaultdict
from pathlib import Path

# ── Ensure project root on sys.path when run as a module ──────────────────────
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from sqlalchemy import text

from agents.batching import compute_aisle_features_snapshot
from config import MODEL_PATH, OUTPUT_DIR
from db.models import AisleSegment, StorageLocation, WaveAssignment
from db.session import SyncSessionLocal
from simulation.warehouse_graph import build_graph
from simulation.replication_runner import ReplicationConfig, aggregate_metrics, run_replications

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(name)s  %(levelname)s  %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("dtwo.scripts.run_rq1_joint")

# ── Paths ──────────────────────────────────────────────────────────────────────
# MODEL_PATH and OUTPUT_DIR are now imported from config.py for consistency.
OUTPUT_CSV = OUTPUT_DIR / "rq1_joint.csv"

# ── RQ1 three conditions ───────────────────────────────────────────────────────
# (condition_label, batching_algo, routing_algo, penalty_weight, balance_weight)
# S11 fix: dtwo_joint penalty_weight raised 0.5 → 1.5 so the congestion
# penalty term actively steers batches away from predicted hot aisles rather
# than acting as a minor tie-breaker that the savings objective overrides.
# S12 fix: dtwo_joint balance_weight=0.5 engages the workload-balance penalty.
# balance_weight=0.0 for fcfs_baseline and sequential preserves their original
# behaviour (FCFS and seed-based CW with no balance correction).
RQ1_CONDITIONS: list[tuple[str, str, str, float, float]] = [
    ("fcfs_baseline", "fcfs",          "s_shape",          0.0, 0.0),
    ("sequential",    "ml_predictive", "s_shape",          0.5, 0.0),
    ("dtwo_joint",    "ml_predictive", "congestion_aware", 1.5, 0.1),
]

_SEP = "─" * 88


# ── DB helpers (identical pattern to run_rq2_ablation.py) ─────────────────────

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
    logger.info(f"Selected {len(wave_ids)} waves: {wave_ids}")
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

    # historical_blocking_rates from congestion_logs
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

    # sku_densities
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

    # cross_aisle_proximities and aisle_geometry (both built from aisle_segments)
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

    # per-wave snapshots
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

    logger.info(
        f"AisleFeatures snapshots built for {len(aisle_features_map)} waves"
    )
    return aisle_features_map, aisle_geometry


# ── Statistical helpers ────────────────────────────────────────────────────────

def _cliffs_delta(a_vals: list[float], b_vals: list[float]) -> float:
    """
    Cliff's delta: P(b < a) − P(b > a).

    Positive value → b tends to be lower than a (improvement).
    Range: [−1, 1].
    Magnitude interpretation: |d| ≥ 0.474 large, ≥ 0.33 medium, ≥ 0.147 small.
    """
    n = len(a_vals) * len(b_vals)
    if n == 0:
        return 0.0
    less = sum(1 for a in a_vals for b in b_vals if b < a)
    more = sum(1 for a in a_vals for b in b_vals if b > a)
    return (less - more) / n


# ── Print helpers ──────────────────────────────────────────────────────────────

def _print_results_table(
    summaries: list[dict],
    n_waves: int,
    n_reps: int,
    wilcoxon_stat: float,
    p_value: float,
    cliffs_d: float,
) -> None:
    display_labels = [
        "(a) FCFS baseline",
        "(b) Sequential",
        "(c) DTWO joint",
    ]

    print()
    print(f"  RQ1 Joint vs. Sequential Results ({n_waves} waves × {n_reps} replications each)")
    print("  " + _SEP)
    print(
        f"  {'Condition':<20} │ {'Fulfill. (s)':^18} │ {'Travel (cm)':^18} │ "
        f"{'Cong. idx':^18} │ {'Labor util.'}"
    )
    print(
        "  " + "─" * 20 + "─┼─" + "─" * 18 + "─┼─" + "─" * 18 + "─┼─"
        + "─" * 18 + "─┼─" + "─" * 10
    )

    for label, summary in zip(display_labels, summaries):
        ft = summary.get("fulfillment_time_s", {})
        tt = summary.get("total_travel_cm",    {})
        ci = summary.get("congestion_index",   {})
        lu = summary.get("labor_utilization",  {})

        ft_str = f"{ft['mean']:>6.1f} ± {ft['std']:>5.1f}" if ft else "   N/A"
        tt_str = f"{tt['mean']:>6.0f} ± {tt['std']:>5.0f}" if tt else "   N/A"
        ci_str = f"{ci['mean']:.3f} ± {ci['std']:.3f}"     if ci else "  N/A"
        lu_str = f"{lu['mean']:.3f}"                        if lu else " N/A"

        print(
            f"  {label:<20} │ {ft_str:^18} │ {tt_str:^18} │ "
            f"{ci_str:^18} │ {lu_str}"
        )

    print("  " + _SEP)
    sig = "significant" if p_value < 0.05 else "not significant"
    print(
        f"  Statistical test (a vs c): "
        f"W={wilcoxon_stat:.1f}  p={p_value:.4f}  "
        f"Cliff's δ={cliffs_d:.3f}  [{sig}]"
    )
    print(f"  Values: mean ± std  |  95% CI in {OUTPUT_CSV}")
    print()


# ── CSV export ─────────────────────────────────────────────────────────────────

_CSV_COLUMNS = [
    "rq_tag",
    "condition",
    "replication_index",
    "wave_id",
    "random_seed",
    "fulfillment_time_s",
    "total_travel_cm",
    "total_blocks",
    "congestion_index",
    "labor_utilization",
    "throughput_lines_per_min",
    "wave_balance_score",
]


def _save_csv(all_condition_results: list[tuple[str, list[dict]]]) -> None:
    """Save full replication-level results to output/results/rq1_joint.csv."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    with OUTPUT_CSV.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=_CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()

        for condition_label, results in all_condition_results:
            for row in results:
                out_row = {col: row.get(col, "") for col in _CSV_COLUMNS}
                out_row["rq_tag"] = "RQ1"
                out_row["condition"] = condition_label
                writer.writerow(out_row)

    logger.info(f"Results saved to {OUTPUT_CSV}")


# ── Main ───────────────────────────────────────────────────────────────────────

def main(n_waves: int = 50, n_reps: int = 50) -> None:
    t_start = time.perf_counter()

    print()
    print("  ╔══════════════════════════════════════════════════════════╗")
    print("  ║   DTWO — RQ1 Joint vs. Sequential Optimization (S10)   ║")
    print("  ╚══════════════════════════════════════════════════════════╝")
    print()

    with SyncSessionLocal() as session:
        # ── Step 1: Load waves ────────────────────────────────────────────────
        print(f"  Loading top {n_waves} waves by WaveAssignment count …")
        wave_ids = _load_top_n_waves(session, n_waves)

        # ── Step 2: Build warehouse graph (reads nav_waypoints from DB) ──────────
        print("  Building warehouse graph …")
        G = build_graph(session)

        # ── Step 3: Build maps ────────────────────────────────────────────────
        print("  Building pick_location_map, operator_id_map, quantity_map …")
        pick_location_map, operator_id_map, quantity_map = _build_wave_maps(
            session, wave_ids
        )

        print("  Building aisle_segment_map …")
        aisle_segment_map = _build_aisle_segment_map(session)

        print("  Building location_aisle_map …")
        location_aisle_map = _build_location_aisle_map(session)

        # ── Step 4: Build AisleFeatures snapshots ────────────────────────────
        print("  Computing AisleFeatures snapshots …")
        aisle_features_map, aisle_geometry = _build_aisle_features_map(
            session, wave_ids, aisle_segment_map, location_aisle_map
        )

        # ── Step 5: Verify predictor ──────────────────────────────────────────
        if not MODEL_PATH.exists():
            raise FileNotFoundError(
                f"GBT predictor not found at {MODEL_PATH}.\n"
                "Run scripts/train_predictor.py first."
            )
        print(f"  GBT predictor at {MODEL_PATH} ✓")

        # ── Step 5b: Merge all loaded waves into one super-wave (S11 fix) ─────
        # ROOT CAUSE FIX: with waves run one-at-a-time each wave produced only
        # 2–4 concurrent batches/pickers across 17 aisles — too sparse for any
        # aisle collisions.  Merging all N waves into a single super-wave means
        # all pickers (≥15–20) launch simultaneously at T=0, guaranteeing
        # enough density to force aisle-level blocking events.
        #
        # TROLLEY_CAPACITY=27 → expected pickers ≈ total_WAs // 27 + 1
        # 50 waves × ~100 WAs avg → ~185 concurrent pickers across 17 aisles
        # → expected aisle queue depth ≈ 10–11 → congestion_index 10–20 %
        #
        # The super-wave uses wave_id = SUPER_WAVE_ID (-999) which is synthetic
        # and does not require a row in picking_waves; SimulationRun has no
        # wave_id FK so the DB insert is safe.
        SUPER_WAVE_ID = -999
        _merged_pick: dict[int, str] = {}
        _merged_op:   dict[int, int] = {}
        _merged_qty:  dict[int, int] = {}
        for _wid in wave_ids:
            _merged_pick.update(pick_location_map.get(_wid, {}))
            _merged_op.update(operator_id_map.get(_wid, {}))
            _merged_qty.update(quantity_map.get(_wid, {}))

        # AisleFeatures snapshot: use the largest wave's snapshot as a
        # representative baseline (adequate for GBT batching input).
        _merged_aisle_feats = aisle_features_map.get(wave_ids[0], {})

        # Replace all maps with the single merged super-wave
        wave_ids          = [SUPER_WAVE_ID]
        pick_location_map = {SUPER_WAVE_ID: _merged_pick}
        operator_id_map   = {SUPER_WAVE_ID: _merged_op}
        quantity_map      = {SUPER_WAVE_ID: _merged_qty}
        aisle_features_map = {SUPER_WAVE_ID: _merged_aisle_feats}

        n_merged = len(_merged_pick)
        expected_pickers = n_merged // 27 + 1
        print(
            f"  Super-wave created: {n_merged} WAs from {n_waves} waves "
            f"→ ~{expected_pickers} concurrent pickers "
            f"(TROLLEY_CAPACITY=27)"
        )

        # ── Step 6: Run 3 conditions ──────────────────────────────────────────
        all_condition_results: list[tuple[str, list[dict]]] = []
        summaries: list[dict] = []

        for condition_label, batching_algo, routing_algo, penalty_weight, balance_weight in RQ1_CONDITIONS:
            print()
            print(
                f"  ── Running '{condition_label}' "
                f"(batching={batching_algo}, routing={routing_algo}, "
                f"β={balance_weight}) × {n_reps} reps ──"
            )
            t_cond_start = time.perf_counter()

            config = ReplicationConfig(
                rq_tag="RQ1",
                condition_label=condition_label,
                batching_algo=batching_algo,
                routing_algo=routing_algo,
                wave_release_strategy="simultaneous",   # all pickers launch at T=0
                congestion_penalty_weight=penalty_weight,
                estimated_wait_time_s=3.0,              # S12: expected blocking delay ≈ BASE_PICK_TIME_S / 2
                balance_weight=balance_weight,          # S12: β=0.5 for dtwo_joint, 0.0 elsewhere
                dataset="footwear",
                n_replications=n_reps,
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
                predictor_path=MODEL_PATH,
                aisle_features_map=aisle_features_map,
                location_aisle_map=location_aisle_map,
                aisle_geometry=aisle_geometry,
            )

            summary = aggregate_metrics(results)
            all_condition_results.append((condition_label, results))
            summaries.append(summary)

            t_cond = time.perf_counter() - t_cond_start
            logger.info(
                f"Condition '{condition_label}' complete in {t_cond:.1f}s "
                f"({n_reps * len(wave_ids)} sim runs)"
            )

    # ── Step 7: Statistical test (a vs c) ────────────────────────────────────
    _, results_a = all_condition_results[0]   # fcfs_baseline
    _, results_c = all_condition_results[2]   # dtwo_joint

    ft_a = [r["fulfillment_time_s"] for r in results_a if "fulfillment_time_s" in r]
    ft_c = [r["fulfillment_time_s"] for r in results_c if "fulfillment_time_s" in r]

    wilcoxon_stat = 0.0
    p_value = 1.0
    cliffs_d = 0.0

    if ft_a and ft_c:
        try:
            from scipy.stats import wilcoxon as _wilcoxon

            # Pair replications by index (zip truncates to shorter)
            paired_a = ft_a[: len(ft_c)]
            paired_c = ft_c[: len(ft_a)]

            if len(paired_a) >= 2 and len(paired_c) >= 2:
                stat_result = _wilcoxon(paired_a, paired_c)
                wilcoxon_stat = float(stat_result.statistic)
                p_value = float(stat_result.pvalue)

            cliffs_d = _cliffs_delta(ft_a, ft_c)
        except ImportError:
            logger.warning("scipy not available — skipping Wilcoxon test")
    else:
        logger.warning("Insufficient data for statistical test")

    # ── Step 8: Print table ───────────────────────────────────────────────────
    _print_results_table(summaries, n_waves, n_reps, wilcoxon_stat, p_value, cliffs_d)

    # ── Step 9: Save CSV ──────────────────────────────────────────────────────
    _save_csv(all_condition_results)

    elapsed_total = time.perf_counter() - t_start
    print(
        f"  Total wall-clock time: {elapsed_total:.1f}s "
        f"({elapsed_total / 60:.1f} minutes)"
    )
    print()
    return str(OUTPUT_CSV)


# ── CLI entry point ────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="DTWO RQ1 Joint vs. Sequential Optimization"
    )
    parser.add_argument(
        "--waves",
        type=int,
        default=50,
        help="Number of waves to load and merge into the super-wave (default: 50)",
    )
    parser.add_argument(
        "--reps",
        type=int,
        default=50,
        help="Number of simulation replications per condition (default: 50)",
    )
    args = parser.parse_args()
    main(n_waves=args.waves, n_reps=args.reps)
