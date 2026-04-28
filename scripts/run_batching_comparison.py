"""
DTWO — Batching Condition Comparison Script (S08)
==================================================
Runs all four RQ2 ablation batching conditions on the largest available
picking wave and prints a formatted comparison table.

Usage (from project/codebase/):
    python -m scripts.run_batching_comparison

Requirements:
    - DATABASE_URL set in environment or .env file
      (postgresql+psycopg://user:password@host:5432/db)
    - PostgreSQL DB running and populated (docker compose up -d db)
    - Trained GBT model at data/models/gbt_predictor.pkl
    - Warehouse graph accessible via simulation.warehouse_graph

Output:
    Batching Condition Comparison (wave_id=NNN, N picks, N pickers)
    ─────────────────────────────────────────────────────────────────
    Condition               │ Batches │ Mean picks/batch │ Mean GBT prob │
    ────────────────────────┼─────────┼──────────────────┼───────────────┤
    (a) FCFS                │       N │             N.NN │        N.NNN  │
    (b) Static penalty      │       N │             N.NN │        N.NNN  │
    (c) Post-hoc penalty    │       N │             N.NN │        N.NNN  │
    (d) ML-predictive       │       N │             N.NN │        N.NNN  │

"Mean GBT prob" = mean of predictor.predict_proba(features) across all
aisle–pick events in the wave, evaluated via the predictor only (not a
full simulation).
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

# ── Ensure project root is in sys.path when run as a script ───────────────────
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import networkx as nx
from sqlalchemy import text
from sqlalchemy.orm import Session

from agents.batching import (
    AisleFeatures,
    Batch,
    compute_aisle_features_snapshot,
    form_congestion_aware_batches,
    form_fcfs_batches,
    form_posthoc_penalty_batches,
    form_static_penalty_batches,
)
from agents.congestion_predictor import CongestionPredictor
from db.session import SyncSessionLocal   # reads DATABASE_URL from env / .env
from db.models import (
    AisleSegment,
    CongestionLog,
    PickingWave,
    StorageLocation,
    WaveAssignment,
)
from simulation.warehouse_graph import build_graph   # S09: was build_warehouse_graph (did not exist)

# ── Configuration ─────────────────────────────────────────────────────────────
# DATABASE_URL is read from the environment (or .env) by db/session.py.
# No credentials are hardcoded here.
NAV_CSV    = Path(__file__).resolve().parents[2] / \
             "datasets/footwear_warehouse/Support_Points_Navigation.csv"
MODEL_PATH = Path("data/models/gbt_predictor.pkl")
PENALTY_WEIGHT = 0.5   # λ for conditions (b) and (d)

_SEPARATOR_WIDTH = 69


# ── DB helpers ────────────────────────────────────────────────────────────────

def _load_largest_wave(session: Session) -> tuple[int, list[WaveAssignment]]:
    """
    Return (wave_id, wave_assignments) for the wave with the most WaveAssignments.
    Raises RuntimeError if no waves are found.
    """
    row = session.execute(
        text(
            "SELECT wave_id, COUNT(*) AS cnt "
            "FROM wave_assignments "
            "GROUP BY wave_id "
            "ORDER BY cnt DESC "
            "LIMIT 1"
        )
    ).fetchone()

    if row is None:
        raise RuntimeError(
            "No WaveAssignment rows found in DB.  "
            "Run scripts/ingest.py and scripts/generate_training_data.py first."
        )

    wave_id = int(row[0])
    was = (
        session.query(WaveAssignment)
        .filter(WaveAssignment.wave_id == wave_id)
        .all()
    )
    return wave_id, was


def _load_aisle_data(
    session: Session,
    was: list[WaveAssignment],
    location_aisle_map: dict[str, str],
) -> tuple[dict[str, int], dict[str, float], dict[str, float], dict[str, float]]:
    """
    Load per-aisle DB data needed for compute_aisle_features_snapshot.

    Returns
    -------
    aisle_segment_map        : aisle_label → aisle_segment_id
    historical_blocking_rates: aisle_label → blocking rate
    sku_densities            : aisle_label → sku_density (approximated from storage locs)
    cross_aisle_proximities  : aisle_label → cross-aisle proximity (cm)
    """
    from agents.feature_engineering import LC_X, CC_X, RC_X

    # aisle_segment_map
    segments = session.query(AisleSegment).all()
    aisle_segment_map: dict[str, int] = {seg.label: seg.id for seg in segments}
    aisle_x_mid: dict[str, float] = {
        seg.label: (seg.x_start_cm + seg.x_end_cm) / 2.0 for seg in segments
    }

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
    historical_blocking_rates: dict[str, float] = {r[0]: float(r[1]) for r in rows}

    # sku_densities — distinct products per aisle / storage locations per aisle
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

    loc_count_rows = session.execute(
        text("SELECT original_location FROM storage_locations")
    ).fetchall()

    def _aisle_from_loc(loc: str) -> str:
        return loc.rsplit("-", 1)[0] if "-" in loc else loc

    from collections import defaultdict
    products_per_aisle: dict[str, float] = defaultdict(float)
    locs_per_aisle:     dict[str, int]   = defaultdict(int)

    for r in sku_rows:
        products_per_aisle[_aisle_from_loc(str(r[0]))] += float(r[1])
    for r in loc_count_rows:
        locs_per_aisle[_aisle_from_loc(str(r[0]))] += 1

    sku_densities: dict[str, float] = {}
    for aisle in set(products_per_aisle) | set(locs_per_aisle):
        n_locs = locs_per_aisle.get(aisle, 0)
        sku_densities[aisle] = (
            products_per_aisle.get(aisle, 0.0) / n_locs if n_locs > 0 else 0.0
        )

    # cross_aisle_proximities from segment x_mid
    cross_aisle_proximities: dict[str, float] = {}
    for aisle, x_mid in aisle_x_mid.items():
        cross_aisle_proximities[aisle] = min(
            abs(x_mid - LC_X), abs(x_mid - CC_X), abs(x_mid - RC_X)
        )

    return (
        aisle_segment_map,
        historical_blocking_rates,
        sku_densities,
        cross_aisle_proximities,
    )


# ── Evaluation helper ─────────────────────────────────────────────────────────

def _mean_gbt_prob(
    batches: list[Batch],
    wa_aisle: dict[int, str],
    proba_cache: dict[str, float],
) -> float:
    """
    Mean GBT blocking probability across all aisle–pick events in a batch set.

    For each pick in each batch, look up the predicted probability of the
    pick's aisle.  Returns the mean across all picks.
    Does NOT run a full simulation — predictor only.
    """
    probs: list[float] = []
    for batch in batches:
        for wa_id in batch.wave_assignment_ids:
            aisle = wa_aisle.get(wa_id, "unknown")
            probs.append(proba_cache.get(aisle, 0.0))
    return sum(probs) / len(probs) if probs else 0.0


def _mean_picks_per_batch(batches: list[Batch]) -> float:
    if not batches:
        return 0.0
    total = sum(len(b.wave_assignment_ids) for b in batches)
    return total / len(batches)


# ── Main ───────────────────────────────────────────────────────────────────────

def main() -> None:
    print("\n  Loading database connection …")
    with SyncSessionLocal() as session:
        # ── Load wave ─────────────────────────────────────────────────────────
        wave_id, was = _load_largest_wave(session)
        n_picks = len(was)
        print(f"  Loaded wave_id={wave_id}: {n_picks} WaveAssignments")

        # ── Build location → aisle map ────────────────────────────────────────
        location_aisle_map: dict[str, str] = {}
        for wa in was:
            if wa.location and wa.location.original_location:
                loc   = wa.location.original_location
                aisle = loc.rsplit("-", 1)[0] if "-" in loc else loc
                location_aisle_map[loc] = aisle

        wa_aisle: dict[int, str] = {}
        for wa in was:
            if wa.location and wa.location.original_location:
                loc = wa.location.original_location
                wa_aisle[wa.id] = location_aisle_map.get(loc, loc.rsplit("-", 1)[0])

        # ── Load aisle DB data ────────────────────────────────────────────────
        (
            aisle_segment_map,
            historical_blocking_rates,
            sku_densities,
            cross_aisle_proximities,
        ) = _load_aisle_data(session, was, location_aisle_map)

        # ── Build AisleFeatures snapshot ──────────────────────────────────────
        snapshot = compute_aisle_features_snapshot(
            wave_assignments=was,
            aisle_segment_map=aisle_segment_map,
            historical_blocking_rates=historical_blocking_rates,
            sku_densities=sku_densities,
            cross_aisle_proximities=cross_aisle_proximities,
            time_since_release_s=0.0,
            location_aisle_map=location_aisle_map,
        )

        # ── Load predictor ────────────────────────────────────────────────────
        if not MODEL_PATH.exists():
            raise FileNotFoundError(
                f"Trained GBT model not found at {MODEL_PATH}. "
                "Run scripts/train_predictor.py first."
            )
        print(f"  Loading GBT predictor from {MODEL_PATH} …")
        predictor = CongestionPredictor(model_path=MODEL_PATH)

        # Pre-compute predict_proba per aisle (cached)
        proba_cache: dict[str, float] = {}
        for aisle, af in snapshot.items():
            proba_cache[aisle] = predictor.predict_proba(af.to_dict())
        for aisle in set(wa_aisle.values()):
            if aisle not in proba_cache:
                proba_cache[aisle] = 0.0

        # ── Load warehouse graph ──────────────────────────────────────────────
        print("  Building warehouse graph …")
        try:
            if NAV_CSV.exists():
                G = build_graph(session, NAV_CSV)
            else:
                raise FileNotFoundError(f"Navigation CSV not found: {NAV_CSV}")
        except Exception as exc:
            print(f"  WARNING: Could not build warehouse graph ({exc}).")
            print("  Condition (d) will fall back to FCFS.")
            G = None

        # ── Run all four conditions ───────────────────────────────────────────
        results: list[dict] = []

        conditions = [
            ("(a) FCFS",           None,      "fcfs"),
            ("(b) Static penalty", None,      "static"),
            ("(c) Post-hoc",       None,      "posthoc"),
            ("(d) ML-predictive",  None,      "ml"),
        ]

        print("  Running batching conditions …\n")

        # (a) FCFS
        t0 = time.perf_counter()
        batches_a = form_fcfs_batches(was)
        elapsed_a = (time.perf_counter() - t0) * 1000.0
        results.append({
            "label":   "(a) FCFS",
            "batches": batches_a,
            "ms":      elapsed_a,
        })

        # (b) Static penalty
        t0 = time.perf_counter()
        batches_b = form_static_penalty_batches(
            wave_assignments=was,
            aisle_features=snapshot,
            penalty_weight=PENALTY_WEIGHT,
            location_aisle_map=location_aisle_map,
        )
        elapsed_b = (time.perf_counter() - t0) * 1000.0
        results.append({
            "label":   "(b) Static penalty",
            "batches": batches_b,
            "ms":      elapsed_b,
        })

        # (c) Post-hoc penalty
        t0 = time.perf_counter()
        batches_c = form_posthoc_penalty_batches(
            wave_assignments=was,
            predictor=predictor,
            aisle_features=snapshot,
            location_aisle_map=location_aisle_map,
        )
        elapsed_c = (time.perf_counter() - t0) * 1000.0
        results.append({
            "label":   "(c) Post-hoc penalty",
            "batches": batches_c,
            "ms":      elapsed_c,
        })

        # (d) ML-predictive
        t0 = time.perf_counter()
        batches_d = form_congestion_aware_batches(
            wave_assignments=was,
            predictor=predictor,
            aisle_features=snapshot,
            G=G,
            penalty_weight=PENALTY_WEIGHT,
            location_aisle_map=location_aisle_map,
        )
        elapsed_d = (time.perf_counter() - t0) * 1000.0
        results.append({
            "label":   "(d) ML-predictive",
            "batches": batches_d,
            "ms":      elapsed_d,
        })

    # ── Print comparison table ────────────────────────────────────────────────
    n_pickers = len(results[0]["batches"])   # FCFS determines baseline picker count
    print(f"  Batching Condition Comparison (wave_id={wave_id}, {n_picks} picks, {n_pickers} pickers)")
    print("  " + "─" * _SEPARATOR_WIDTH)
    print(
        f"  {'Condition':<24}│ {'Batches':>7} │ {'Mean picks/batch':>16} │ "
        f"{'Mean GBT prob':>13} │ {'Time (ms)':>9}"
    )
    print(
        "  " + "─" * 24 + "┼" + "─" * 9 + "┼" + "─" * 18 + "┼"
        + "─" * 15 + "┼" + "─" * 11
    )

    for r in results:
        batches   = r["batches"]
        label     = r["label"]
        n_batches = len(batches)
        mean_ppb  = _mean_picks_per_batch(batches)
        mean_prob = _mean_gbt_prob(batches, wa_aisle, proba_cache)
        elapsed   = r["ms"]

        print(
            f"  {label:<24}│ {n_batches:>7} │ {mean_ppb:>16.2f} │ "
            f"{mean_prob:>13.3f} │ {elapsed:>9.1f}"
        )

    print("  " + "─" * _SEPARATOR_WIDTH)
    print()

    # ── Coverage check ────────────────────────────────────────────────────────
    for r in results:
        all_ids = {wa_id for b in r["batches"] for wa_id in b.wave_assignment_ids}
        expected = {wa.id for wa in was}
        missing  = expected - all_ids
        extra    = all_ids - expected
        if missing or extra:
            print(
                f"  WARNING [{r['label']}]: "
                f"missing={len(missing)} picks, extra={len(extra)} picks"
            )
        else:
            print(f"  Coverage [{r['label']}]: ✓ all {len(expected)} picks covered")

    print()


if __name__ == "__main__":
    main()
