"""
DTWO Smoke Test — End-to-End Wave Simulation
=============================================
Selects the first picking wave from DB, forms FCFS batches,
runs the S-shape SimPy simulation, and verifies PickEvents
and SimulationMetrics are persisted.

Usage:
    python -m scripts.run_smoke_test [--wave-number N]
"""
from __future__ import annotations

import argparse
import logging
import sys
import uuid
from pathlib import Path

from db.session import get_sync_session
from db.models import (
    PickingWave, WaveAssignment, StorageLocation,
    AisleSegment, SimulationRun, SimulationMetric, PickEvent,
)
from agents.batching import form_fcfs_batches
from simulation.warehouse_graph import build_graph
from simulation.warehouse_env import run_wave_simulation

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("dtwo.smoke_test")

# Path relative to project/codebase/ (working directory when invoked
# via `python -m scripts.run_smoke_test`)
NAV_CSV = Path(__file__).resolve().parents[2] / (
    "datasets/footwear_warehouse/Support_Points_Navigation.csv"
)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="DTWO end-to-end smoke test — simulate one picking wave"
    )
    parser.add_argument(
        "--wave-number",
        type=int,
        default=None,
        help="Specific wave number to simulate (default: first in DB)",
    )
    args = parser.parse_args()

    if not NAV_CSV.exists():
        logger.error(f"Navigation CSV not found: {NAV_CSV}")
        sys.exit(1)

    with get_sync_session() as session:
        # ── Load one wave ─────────────────────────────────────
        query = session.query(PickingWave)
        if args.wave_number:
            query = query.filter(PickingWave.wave_number == args.wave_number)
        wave = query.order_by(PickingWave.wave_number).first()

        if wave is None:
            logger.error("No picking waves in DB — run ingest first")
            sys.exit(1)

        logger.info(f"Simulating wave #{wave.wave_number} (id={wave.id})")

        # ── Load wave assignments ─────────────────────────────
        assignments = (
            session.query(WaveAssignment)
            .filter(WaveAssignment.wave_id == wave.id)
            .all()
        )
        if not assignments:
            logger.error(f"No wave assignments for wave #{wave.wave_number}")
            sys.exit(1)

        logger.info(f"  Wave assignments: {len(assignments)}")

        # ── Build maps ────────────────────────────────────────
        # wa_id → original_location
        pick_location_map: dict[int, str] = {}
        for wa in assignments:
            if wa.location_id is not None:
                loc = session.get(StorageLocation, wa.location_id)
                if loc:
                    pick_location_map[wa.id] = loc.original_location

        logger.info(
            f"  Locations resolved: {len(pick_location_map)} / {len(assignments)}"
        )

        # aisle_label → aisle_segment_id
        aisle_segments = session.query(AisleSegment).all()
        aisle_segment_map = {a.label: a.id for a in aisle_segments}
        logger.info(f"  Aisle segments loaded: {len(aisle_segment_map)}")

        if not aisle_segment_map:
            logger.error(
                "aisle_segments table is empty — run populate_aisle_segments first"
            )
            sys.exit(1)

        # wa_id → operator_id (use wave operator for all picks in this wave)
        operator_id  = wave.operator_id or 1
        operator_id_map = {wa.id: operator_id for wa in assignments}

        # ── Build warehouse graph ─────────────────────────────
        logger.info("Building warehouse graph...")
        G = build_graph(session, NAV_CSV)
        logger.info(
            f"  Graph: {G.number_of_nodes()} nodes, "
            f"{G.number_of_edges()} edges"
        )

        # ── Form FCFS batches ─────────────────────────────────
        batches = form_fcfs_batches(assignments)
        logger.info(f"  FCFS batches formed: {len(batches)}")

        # ── Create SimulationRun record ───────────────────────
        sim_run = SimulationRun(
            run_uuid=str(uuid.uuid4()),
            rq_tag="SMOKE",
            condition_label="fcfs_sshape",
            batching_algo="fcfs",
            routing_algo="s_shape",
            wave_release_strategy="fixed",
            dataset="footwear",
            replication_index=1,
            random_seed=42,
            status="running",
        )
        session.add(sim_run)
        session.flush()
        logger.info(f"  SimulationRun id={sim_run.id}")

        # ── Run SimPy simulation ──────────────────────────────
        logger.info("Running SimPy simulation...")
        metrics = run_wave_simulation(
            wave_id=wave.id,
            simulation_run_id=sim_run.id,
            session=session,
            G=G,
            batches=batches,
            pick_location_map=pick_location_map,
            aisle_segment_map=aisle_segment_map,
            operator_id_map=operator_id_map,
        )
        logger.info(f"  Simulation metrics: {metrics}")

        # ── Persist SimulationMetric rows (all 6 primary metrics) ─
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

        # Mark run complete
        sim_run.status = "completed"
        session.commit()
        logger.info("SimulationRun committed with status=completed")

        # ── Verify in DB ──────────────────────────────────────
        n_picks = (
            session.query(PickEvent)
            .join(WaveAssignment)
            .filter(WaveAssignment.wave_id == wave.id)
            .count()
        )
        n_metrics = (
            session.query(SimulationMetric)
            .filter(SimulationMetric.run_id == sim_run.id)
            .count()
        )

        logger.info(f"  PickEvents in DB for this wave: {n_picks}")
        logger.info(f"  SimulationMetrics in DB: {n_metrics}")

        assert n_picks > 0,    "FAIL: no PickEvents written"
        assert n_metrics >= 6, "FAIL: expected ≥6 SimulationMetrics"

        # Assert all 6 metric keys are present in the returned dict
        for required_key in (
            "fulfillment_time_s",
            "total_travel_cm",
            "total_blocks",
            "congestion_index",
            "labor_utilization",
            "throughput_lines_per_min",
            "wave_balance_score",
        ):
            assert required_key in metrics, (
                f"FAIL: metric key '{required_key}' missing from simulation result"
            )

        # ── Print summary table ───────────────────────────────
        n_congestion_logs = (
            session.query(__import__("db.models", fromlist=["CongestionLog"]).CongestionLog)
            .filter_by(simulation_run_id=sim_run.id)
            .count()
        )

        sep    = "─" * 58
        sep_hd = "─" * 30 + "┬" + "─" * 26
        sep_row= "─" * 30 + "┼" + "─" * 26

        print(f"\n┌{sep}┐")
        print(f"│  SMOKE TEST RESULTS — Wave #{wave.wave_number:<28}│")
        print(f"├{sep_hd}┤")
        print(f"│  {'Metric':<28}│  {'Value':<24}│")
        print(f"├{sep_row}┤")
        print(f"│  {'Fulfillment time':<28}│  {metrics['fulfillment_time_s']:<21.1f} s │")
        print(f"│  {'Total travel distance':<28}│  {metrics['total_travel_cm']:<21.0f} cm│")
        print(f"│  {'Congestion index':<28}│  {metrics['congestion_index']:<24.3f}│")
        print(f"│  {'Labor utilization':<28}│  {metrics['labor_utilization']:<24.3f}│")
        print(f"│  {'Throughput':<28}│  {metrics['throughput_lines_per_min']:<17.2f} lines/min│")
        print(f"│  {'Wave balance score':<28}│  {metrics['wave_balance_score']:<24.3f}│")
        print(f"│  {'Batches formed':<28}│  {len(batches):<24}│")
        print(f"│  {'PickEvents written':<28}│  {n_picks:<24}│")
        print(f"│  {'CongestionLogs written':<28}│  {n_congestion_logs:<24}│")
        print(f"└{'─' * 30}┴{'─' * 26}┘")

        logger.info("SMOKE TEST PASSED ✅")


if __name__ == "__main__":
    main()
