"""
DTWO — RQ2 Four-Condition Ablation Study (S09)
================================================
Runs the full RQ2 ablation experiment across four batching+routing conditions:

  (a) No awareness      — FCFS batching,           S-shape routing
  (b) Static penalty    — Static-penalty batching,  S-shape routing
  (c) Post-hoc penalty  — Post-hoc batching,        S-shape routing
  (d) ML-predictive     — ML-predictive batching,   congestion-aware routing

Usage (from project/codebase/):
    python -m scripts.run_rq2_ablation [--waves N] [--reps N]

Defaults: --waves 10  --reps 50

Requirements:
    - DATABASE_URL set in environment or .env file
    - PostgreSQL running and populated (docker compose up -d db)
    - Trained GBT model at data/models/gbt_predictor.pkl
    - Navigation CSV at datasets/footwear_warehouse/Support_Points_Navigation.csv

Output:
    - Formatted results table printed to stdout
    - Full replication-level results saved to output/results/rq2_ablation.csv

CSV columns: condition, replication_index, wave_id, random_seed,
             fulfillment_time_s, total_travel_cm, total_blocks,
             congestion_index, labor_utilization,
             throughput_lines_per_min, wave_balance_score

Execution budget: 4 conditions × 10 waves × 50 reps = 2,000 simulation runs.
Target: < 30 minutes wall-clock on a single CPU core.
"""
from __future__ import annotations

import argparse
import csv
import logging
import sys
import time
from collections import defaultdict
from pathlib import Path

# ── Ensure project root is in sys.path when run as a script ───────────────────
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from sqlalchemy import text

from agents.batching import compute_aisle_features_snapshot
from agents.congestion_predictor import CongestionPredictor
from db.session import SyncSessionLocal   # reads DATABASE_URL from env / .env
from db.models import AisleSegment, StorageLocation, WaveAssignment
from simulation.warehouse_graph import build_graph
from simulation.replication_runner import ReplicationConfig, run_replications, aggregate_metrics

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(name)s  %(levelname)s  %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("dtwo.scripts.run_rq2_ablation")

# ── Paths ──────────────────────────────────────────────────────────────────────
# NAV_CSV removed — nav_waypoints are now in DB after ingest (S12).
MODEL_PATH    = Path("data/models/gbt_predictor.pkl")
OUTPUT_DIR    = Path(__file__).resolve().parents[3] / "output" / "results"
OUTPUT_CSV    = OUTPUT_DIR / "rq2_ablation.csv"

# ── RQ2 four conditions ────────────────────────────────────────────────────────
# Each tuple: (condition_label, batching_algo, routing_algo, penalty_weight)
RQ2_CONDITIONS: list[tuple[str, str, str, float]] = [
    ("no_awareness",  "fcfs",            "s_shape",            0.0),
    ("static_penalty","static_penalty",  "s_shape",            0.5),
    ("posthoc_penalty","posthoc_penalty","s_shape",            0.5),
    ("ml_predictive", "ml_predictive",   "congestion_aware",   0.5),
]

_SEP = "─" * 88


# ── DB helpers ─────────────────────────────────────────────────────────────────

def _load_top_n_waves(session, n: int) -> list[int]:
    """Return the IDs of the N largest waves by WaveAssignment count."""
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
            "No WaveAssignment rows found in DB.  "
            "Run scripts/ingest.py first."
        )
    wave_ids = [int(r[0]) for r in rows]
    logger.info(f"Selected {len(wave_ids)} waves: {wave_ids}")
    return wave_ids


def _build_wave_maps(
    session,
    wave_ids: list[int],
) -> tuple[
    dict[int, dict[int, str]],   # pick_location_map
    dict[int, dict[int, int]],   # operator_id_map
    dict[int, dict[int, int]],   # quantity_map
]:
    """
    Build pick_location_map, operator_id_map, and quantity_map for all waves.

    Each map: wave_id → {wa_id: value}

    Loads WaveAssignment rows with their associated StorageLocation.
    Falls back gracefully if operator_id or location is NULL.
    """
    pick_location_map: dict[int, dict[int, str]]  = defaultdict(dict)
    operator_id_map:   dict[int, dict[int, int]]  = defaultdict(dict)
    quantity_map:      dict[int, dict[int, int]]  = defaultdict(dict)

    for wave_id in wave_ids:
        was: list[WaveAssignment] = (
            session.query(WaveAssignment)
            .filter(WaveAssignment.wave_id == wave_id)
            .all()
        )
        for wa in was:
            loc_code = (
                wa.location.original_location
                if wa.location else None
            )
            if loc_code:
                pick_location_map[wave_id][wa.id] = loc_code
            quantity_map[wave_id][wa.id] = wa.quantity_to_pick

            # Operator: derive from wave's primary operator or fallback to 1
            # WaveAssignment has no direct operator column — use wave operator
            op_id = 1
            if wa.wave and wa.wave.operator_id is not None:
                op_id = wa.wave.operator_id
            operator_id_map[wave_id][wa.id] = op_id

    return (
        dict(pick_location_map),
        dict(operator_id_map),
        dict(quantity_map),
    )


def _build_aisle_segment_map(session) -> dict[str, int]:
    """Build aisle_label → aisle_segment_id from the aisle_segments table."""
    segments: list[AisleSegment] = session.query(AisleSegment).all()
    return {seg.label: seg.id for seg in segments}


def _build_location_aisle_map(session) -> dict[str, str]:
    """Build original_location → aisle_label for all storage locations."""
    locs: list[StorageLocation] = session.query(StorageLocation).all()
    result: dict[str, str] = {}
    for loc in locs:
        aisle = loc.original_location.rsplit("-", 1)[0]
        result[loc.original_location] = aisle
    return result


def _build_aisle_features_map(
    session,
    wave_ids: list[int],
    aisle_segment_map: dict[str, int],
    location_aisle_map: dict[str, str],
) -> tuple[dict[int, dict], dict[str, tuple[float, float]]]:
    """
    Build aisle_features_map: wave_id → aisle_label → AisleFeatures snapshot.

    Computes all the lookup dicts needed by compute_aisle_features_snapshot()
    once from the DB, then calls the snapshot function per wave.

    Returns
    -------
    aisle_features_map : dict[wave_id, dict[aisle_label, AisleFeatures]]
    aisle_geometry     : dict[aisle_label, (x_mid_cm, aisle_width_cm)]
        Spatial geometry used to compute active_pickers_radius at inference
        time with the same spatial filter as feature_engineering.py.
    """
    from agents.feature_engineering import LC_X, CC_X, RC_X

    # ── historical_blocking_rates ────────────────────────────────────────────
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

    # ── sku_densities ─────────────────────────────────────────────────────────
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

    def _aisle_from_loc(loc: str) -> str:
        return loc.rsplit("-", 1)[0] if "-" in loc else loc

    products_per_aisle: dict[str, float] = defaultdict(float)
    locs_per_aisle: dict[str, int]       = defaultdict(int)
    for r in sku_rows:
        products_per_aisle[_aisle_from_loc(str(r[0]))] += float(r[1])
    for r in loc_rows:
        locs_per_aisle[_aisle_from_loc(str(r[0]))] += 1

    sku_densities: dict[str, float] = {}
    for aisle in set(products_per_aisle) | set(locs_per_aisle):
        n_locs = locs_per_aisle.get(aisle, 0)
        sku_densities[aisle] = (
            products_per_aisle.get(aisle, 0.0) / n_locs if n_locs > 0 else 0.0
        )

    # ── cross_aisle_proximities and aisle_geometry from aisle_segments ────────
    segments: list[AisleSegment] = session.query(AisleSegment).all()
    cross_aisle_proximities: dict[str, float] = {}
    aisle_geometry: dict[str, tuple[float, float]] = {}
    for seg in segments:
        x_mid = (seg.x_start_cm + seg.x_end_cm) / 2.0
        aisle_width = abs(seg.x_end_cm - seg.x_start_cm)
        cross_aisle_proximities[seg.label] = min(
            abs(x_mid - LC_X), abs(x_mid - CC_X), abs(x_mid - RC_X)
        )
        aisle_geometry[seg.label] = (x_mid, max(aisle_width, 1.0))

    # ── Build per-wave snapshots ──────────────────────────────────────────────
    aisle_features_map: dict[int, dict] = {}
    for wave_id in wave_ids:
        was: list[WaveAssignment] = (
            session.query(WaveAssignment)
            .filter(WaveAssignment.wave_id == wave_id)
            .all()
        )
        snapshot = compute_aisle_features_snapshot(
            wave_assignments=was,
            aisle_segment_map=aisle_segment_map,
            historical_blocking_rates=historical_blocking_rates,
            sku_densities=sku_densities,
            cross_aisle_proximities=cross_aisle_proximities,
            time_since_release_s=0.0,
            location_aisle_map=location_aisle_map,
        )
        aisle_features_map[wave_id] = snapshot

    logger.info(
        f"AisleFeatures snapshots built for {len(aisle_features_map)} waves"
    )
    return aisle_features_map, aisle_geometry


# ── Printing helpers ───────────────────────────────────────────────────────────

def _print_results_table(
    condition_labels: list[str],
    summaries: list[dict],
    n_waves: int,
    n_reps: int,
) -> None:
    """Print the RQ2 ablation results table in the specified format."""
    display_labels = [
        "(a) No awareness",
        "(b) Static penalty",
        "(c) Post-hoc",
        "(d) ML-predictive",
    ]

    print()
    print(f"  RQ2 Ablation Results ({n_waves} waves × {n_reps} replications each)")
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
        ft  = summary.get("fulfillment_time_s",       {})
        tt  = summary.get("total_travel_cm",           {})
        ci  = summary.get("congestion_index",          {})
        lu  = summary.get("labor_utilization",         {})

        ft_str = (
            f"{ft['mean']:>6.1f} ± {ft['std']:>5.1f}"
            if ft else "   N/A"
        )
        tt_str = (
            f"{tt['mean']:>6.0f} ± {tt['std']:>5.0f}"
            if tt else "   N/A"
        )
        ci_str = (
            f"{ci['mean']:.3f} ± {ci['std']:.3f}"
            if ci else "  N/A"
        )
        lu_str = (
            f"{lu['mean']:.3f}"
            if lu else " N/A"
        )

        print(
            f"  {label:<20} │ {ft_str:^18} │ {tt_str:^18} │ "
            f"{ci_str:^18} │ {lu_str}"
        )

    print("  " + _SEP)
    print(f"  Values: mean ± std  |  95% CI in {OUTPUT_CSV}")
    print()


# ── CSV export ─────────────────────────────────────────────────────────────────

_CSV_COLUMNS = [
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
    """Save full replication-level results to output/results/rq2_ablation.csv."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    with OUTPUT_CSV.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=_CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()

        for condition_label, results in all_condition_results:
            for row in results:
                out_row = {col: row.get(col, "") for col in _CSV_COLUMNS}
                out_row["condition"] = condition_label
                writer.writerow(out_row)

    logger.info(f"Results saved to {OUTPUT_CSV}")


# ── Main ───────────────────────────────────────────────────────────────────────

def main(n_waves: int = 10, n_reps: int = 50) -> None:
    t_start = time.perf_counter()

    print()
    print("  ╔══════════════════════════════════════════════════════════╗")
    print("  ║     DTWO — RQ2 Four-Condition Ablation Study (S09)      ║")
    print("  ╚══════════════════════════════════════════════════════════╝")
    print()

    with SyncSessionLocal() as session:
        # ── Step 1: Connect and load waves ────────────────────────────────────
        print(f"  Loading top {n_waves} waves by WaveAssignment count …")
        wave_ids = _load_top_n_waves(session, n_waves)

        # ── Step 2: Build warehouse graph (reads nav_waypoints from DB) ──────────
        print("  Building warehouse graph …")
        G = build_graph(session)

        # ── Step 3: Build all maps ─────────────────────────────────────────────
        print("  Building pick_location_map, operator_id_map, quantity_map …")
        pick_location_map, operator_id_map, quantity_map = _build_wave_maps(
            session, wave_ids
        )

        print("  Building aisle_segment_map …")
        aisle_segment_map = _build_aisle_segment_map(session)

        print("  Building location_aisle_map …")
        location_aisle_map = _build_location_aisle_map(session)

        # ── Step 4: Build AisleFeatures snapshots ─────────────────────────────
        print("  Computing AisleFeatures snapshots for all waves …")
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

        # ── Step 6 & 7: Run 4 conditions ─────────────────────────────────────
        all_condition_results: list[tuple[str, list[dict]]] = []
        summaries: list[dict] = []
        condition_labels: list[str] = []

        for condition_label, batching_algo, routing_algo, penalty_weight in RQ2_CONDITIONS:
            print()
            print(
                f"  ── Running condition '{condition_label}' "
                f"(batching={batching_algo}, routing={routing_algo}) "
                f"× {n_reps} reps ──"
            )
            t_cond_start = time.perf_counter()

            config = ReplicationConfig(
                rq_tag="RQ2",
                condition_label=condition_label,
                batching_algo=batching_algo,
                routing_algo=routing_algo,
                wave_release_strategy="fixed_10min",
                congestion_penalty_weight=penalty_weight,
                estimated_wait_time_s=3.0,              # S12: expected blocking delay ≈ BASE_PICK_TIME_S / 2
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
            condition_labels.append(condition_label)

            elapsed_cond = time.perf_counter() - t_cond_start
            logger.info(
                f"Condition '{condition_label}' complete "
                f"in {elapsed_cond:.1f}s "
                f"({n_reps * len(wave_ids)} sim runs)"
            )

    # ── Step 8: Print results table ───────────────────────────────────────────
    _print_results_table(condition_labels, summaries, n_waves, n_reps)

    # ── Step 9: Save CSV ──────────────────────────────────────────────────────
    _save_csv(all_condition_results)

    elapsed_total = time.perf_counter() - t_start
    print(
        f"  Total wall-clock time: {elapsed_total:.1f}s "
        f"({elapsed_total / 60:.1f} minutes)"
    )
    print()


# ── CLI entry point ────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="DTWO RQ2 Four-Condition Ablation Study"
    )
    parser.add_argument(
        "--waves",
        type=int,
        default=10,
        help="Number of waves to sample (largest by WA count; default: 10)",
    )
    parser.add_argument(
        "--reps",
        type=int,
        default=50,
        help="Number of simulation replications per condition (default: 50)",
    )
    args = parser.parse_args()
    main(n_waves=args.waves, n_reps=args.reps)
