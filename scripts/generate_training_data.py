"""
DTWO Training Data Generator — S07
=====================================
Generates ≥ 48,000 CongestionLog rows for GBT (congestion predictor) training.

Algorithm
---------
1. Connect to PostgreSQL via db/session.py sync engine.
2. Build the warehouse layout graph from Support_Points_Navigation.csv.
3. Query ALL picking_waves and shuffle with seed=42.
4. Group waves into batches of WAVE_BATCH_SIZE (default 50) per simulation run.
   Batching multiple waves together creates multiple pickers per simulation,
   which produces aisle contention and non-zero blocking rates.
5. For each batch, run one FCFS + S-shape simulation via run_wave_simulation().
6. Commit results to DB after each batch; store
   condition_label = "sim_{total_wa_count}" so that feature_engineering.py
   can recover the actual wave size for this simulation run.
7. Print summary: total CongestionLog rows, blocking rate.
8. Validate targets: ≥ 48,000 rows and ≥ 15% blocking rate.

Why batching?
-------------
The footwear dataset has ~11 unique pick locations per wave on average.
With TROLLEY_CAPACITY=27, each single wave produces exactly 1 batch (1 picker).
A lone picker can never be blocked → 0% blocking.
Batching 50 waves/simulation → ~550 picks → ~20 pickers → genuine
aisle contention → meaningful blocking rates (target ≥ 15%).

Execution (from project/codebase/ with venv active):
    python scripts/generate_training_data.py

Requires:
    DATABASE_URL set in environment or .env file (postgresql+psycopg://...)
    Docker stack running — PostgreSQL accessible, schema migrated via Alembic
"""
from __future__ import annotations

import logging
import random
import sys
import traceback
import uuid
from pathlib import Path

# Ensure project/codebase is on sys.path when run as a standalone script
_CODEBASE: Path = Path(__file__).resolve().parents[1]
if str(_CODEBASE) not in sys.path:
    sys.path.insert(0, str(_CODEBASE))

from sqlalchemy.orm import joinedload

from db.session import SyncSessionLocal
from db.models import (
    AisleSegment,
    CongestionLog,
    Operator,
    PickingWave,
    SimulationRun,
    WaveAssignment,
)
from simulation.warehouse_graph import build_graph
from simulation.warehouse_env import run_wave_simulation
from agents.batching import form_fcfs_batches

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
)
logger = logging.getLogger("dtwo.scripts.generate_training_data")

# ── Configuration ──────────────────────────────────────────────────────────────
NAV_CSV_PATH: Path = (
    Path(__file__).resolve().parents[2]
    / "datasets/footwear_warehouse/Support_Points_Navigation.csv"
)
# Select all available waves (capped at actual count in DB)
N_WAVES: int = 10_000
# Waves per simulation run — batching creates multiple concurrent pickers,
# which produces aisle contention and blocking events (critical for GBT training)
WAVE_BATCH_SIZE: int = 50
RANDOM_SEED: int = 42
RQ_TAG: str = "training"


class _WAProxy:
    """Minimal WaveAssignment proxy for FCFS batching (avoids a DB re-query)."""

    __slots__ = ("id", "quantity_to_pick")

    def __init__(self, wa_id: int, qty: int) -> None:
        self.id = wa_id
        self.quantity_to_pick = qty


def main() -> None:  # noqa: C901
    session = SyncSessionLocal()
    try:
        # ── 1. Build warehouse layout graph ─────────────────────────────────
        logger.info("Building warehouse layout graph…")
        G = build_graph(session, NAV_CSV_PATH)

        # ── 2. Build aisle_segment_map: aisle_label → segment_id ────────────
        aisle_segments = session.query(AisleSegment).all()
        aisle_segment_map: dict[str, int] = {
            seg.label: seg.id for seg in aisle_segments
        }
        logger.info(f"Aisle segments loaded: {len(aisle_segment_map)}")

        # ── 2b. Load valid operator IDs ──────────────────────────────────────
        operator_ids: list[int] = [
            row[0] for row in session.query(Operator.id).all()
        ]
        if not operator_ids:
            raise RuntimeError(
                "No operators found in DB — run scripts/ingest.py first."
            )
        logger.info(f"Operators available: {len(operator_ids)}")

        # ── 3. Select wave IDs (all available, shuffled) ─────────────────────
        all_wave_ids: list[int] = [
            row[0] for row in session.query(PickingWave.id).all()
        ]
        if not all_wave_ids:
            raise RuntimeError(
                "No picking waves found in DB — run scripts/ingest.py first."
            )

        random.seed(RANDOM_SEED)
        n_select = min(N_WAVES, len(all_wave_ids))
        selected_wave_ids: list[int] = random.sample(all_wave_ids, n_select)
        logger.info(
            f"Selected {n_select} waves for training "
            f"(batch_size={WAVE_BATCH_SIZE}, seed={RANDOM_SEED})"
        )

        # ── 4. Bulk-load WaveAssignments for selected waves ──────────────────
        was = (
            session.query(WaveAssignment)
            .options(joinedload(WaveAssignment.location))
            .filter(WaveAssignment.wave_id.in_(selected_wave_ids))
            .all()
        )
        logger.info(f"WaveAssignments loaded: {len(was):,}")

        # Build per-wave maps
        # pick_location_map: wave_id → {wa_id: original_location}
        # wave_qty_map:      wave_id → {wa_id: quantity_to_pick}
        pick_location_map: dict[int, dict[int, str]] = {}
        wave_qty_map: dict[int, dict[int, int]] = {}

        for wa in was:
            if wa.location is None:
                continue
            loc_str = wa.location.original_location
            pick_location_map.setdefault(wa.wave_id, {})[wa.id] = loc_str
            wave_qty_map.setdefault(wa.wave_id, {})[wa.id] = wa.quantity_to_pick

        # ── 5. Group waves into batches and simulate each batch ───────────────
        wave_batches = [
            selected_wave_ids[i: i + WAVE_BATCH_SIZE]
            for i in range(0, len(selected_wave_ids), WAVE_BATCH_SIZE)
        ]
        n_batches = len(wave_batches)
        logger.info(f"Simulation batches to run: {n_batches}")

        total_ok = 0
        total_failed = 0

        for batch_idx, batch_wave_ids in enumerate(wave_batches):
            # Combine WA maps from all waves in this batch
            combined_pick_map: dict[int, str] = {}
            combined_qty_map: dict[int, int] = {}
            for wave_id in batch_wave_ids:
                combined_pick_map.update(pick_location_map.get(wave_id, {}))
                combined_qty_map.update(wave_qty_map.get(wave_id, {}))

            if not combined_pick_map:
                logger.warning(
                    f"Batch {batch_idx}: no pick locations — skipping"
                )
                continue

            proxy_was = [
                _WAProxy(wa_id, combined_qty_map.get(wa_id, 1))
                for wa_id in combined_pick_map
            ]
            batches = form_fcfs_batches(proxy_was)  # type: ignore[arg-type]

            # Encode total WA count in condition_label so feature_engineering.py
            # can recover the actual simulation wave_size (see sim_N format)
            condition_label = f"sim_{len(proxy_was)}"

            # Cycle through real operator IDs (round-robin across wa_ids)
            operator_id_map: dict[int, int] = {
                wa_id: operator_ids[i % len(operator_ids)]
                for i, wa_id in enumerate(combined_pick_map)
            }

            sim_run = SimulationRun(
                run_uuid=str(uuid.uuid4()),
                rq_tag=RQ_TAG,
                condition_label=condition_label,
                batching_algo="fcfs",
                routing_algo="s_shape",
                wave_release_strategy="fixed_10min",
                congestion_penalty_weight=0.0,
                dataset="footwear",
                replication_index=1,
                random_seed=RANDOM_SEED,
                status="running",
            )

            try:
                session.add(sim_run)
                session.flush()  # obtain sim_run.id before running simulation

                run_wave_simulation(
                    wave_id=batch_wave_ids[0],   # representative wave_id
                    simulation_run_id=sim_run.id,
                    session=session,
                    G=G,
                    batches=batches,
                    pick_location_map=combined_pick_map,
                    aisle_segment_map=aisle_segment_map,
                    operator_id_map=operator_id_map,
                )
                sim_run.status = "completed"
                session.commit()
                total_ok += 1

                if total_ok % 10 == 0:
                    # Report progress with current log row count
                    current_logs = session.query(CongestionLog).count()
                    logger.info(
                        f"Progress: {total_ok}/{n_batches} batches | "
                        f"log rows so far: {current_logs:,}"
                    )

            except Exception as exc:  # noqa: BLE001
                print(f"\n❌ Batch {batch_idx} FAILED: {exc}", flush=True)
                if total_failed == 0:
                    # Print full traceback only for the first failure
                    traceback.print_exc()
                logger.error(f"Batch {batch_idx} simulation failed: {exc}")
                session.rollback()
                total_failed += 1
                if total_failed >= 5:
                    print(
                        f"\n⛔ Aborting after {total_failed} failures — "
                        "fix the error above and re-run.",
                        flush=True,
                    )
                    break

        # ── 6. Summary statistics ────────────────────────────────────────────
        total_logs: int = session.query(CongestionLog).count()
        blocked_logs: int = (
            session.query(CongestionLog)
            .filter(CongestionLog.was_blocked.is_(True))
            .count()
        )
        blocking_rate = (
            blocked_logs / total_logs * 100 if total_logs > 0 else 0.0
        )

        print()
        print("=" * 58)
        print("  TRAINING DATA GENERATION — SUMMARY")
        print("=" * 58)
        print(f"  Waves selected   :  {n_select:,}")
        print(f"  Batches targeted :  {n_batches}")
        print(f"  Batches completed:  {total_ok}")
        print(f"  Batches failed   :  {total_failed}")
        print(f"  Total log rows   :  {total_logs:,}")
        print(f"  Blocked rows     :  {blocked_logs:,}")
        print(f"  Blocking rate    :  {blocking_rate:.1f}%")
        print("=" * 58)

        # ── 7. Target validation ─────────────────────────────────────────────
        pass_rows = total_logs >= 48_000
        pass_rate = blocking_rate >= 15.0
        print(
            f"  Rows ≥ 48,000    :  {'✅ PASS' if pass_rows else '⚠️  FAIL'}"
            f"  ({total_logs:,})"
        )
        print(
            f"  Blocking ≥ 15%   :  {'✅ PASS' if pass_rate else '⚠️  FAIL'}"
            f"  ({blocking_rate:.1f}%)"
        )
        print("=" * 58)

    finally:
        session.close()


if __name__ == "__main__":
    main()
