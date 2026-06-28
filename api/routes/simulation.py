"""
DTWO API — Simulation Routes (S10 + 3D simulation phase)
===========================================================
Existing endpoints (DO NOT MODIFY):
  POST /simulation/run                  — trigger a simulation (HTTP 202, non-blocking)
  GET  /simulation/{run_id}/results     — full results (blocks until complete or returns partial)
  GET  /simulation/{run_id}/metrics     — lightweight metrics poll (by integer run_id)

New endpoints (3D simulation phase):
  GET  /simulation/runs                 — paginated run list with joined metrics (C4)
  GET  /simulation/runs/{run_uuid}/metrics — 6-metric dict by UUID (C5)

Design constraints:
  - SimPy (run_wave_simulation / run_replications) is SYNCHRONOUS.
    It must never be called directly from an async route.
    Use loop.run_in_executor(app.state.executor, sync_func) instead.

  - POST /simulation/run returns immediately with status="running".
    The background task updates the DB row to "completed" or "failed".

  - Background task uses SyncSessionLocal (not the async session from the route).
    SQLAlchemy sessions are not thread-safe.
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from sqlalchemy import select, text

from agents.batching import compute_aisle_features_snapshot
from api.deps import AsyncDB, CachedGraph, CachedPredictor
from api.schemas import (
    DemoRunResponse,
    MetricSummary,
    RunMetricsResponse,
    SimulationMetricsResponse,
    SimulationResultResponse,
    SimulationRunListItem,
    SimulationRunListResponse,
    SimulationRunRequest,
    SimulationRunResponse,
)
from db.models import (
    AisleSegment,
    SimulationMetric,
    SimulationRun,
    StorageLocation,
    WaveAssignment,
)
from config import MODEL_PATH
from db.session import SyncSessionLocal
from simulation.warehouse_env import run_wave_simulation

logger = logging.getLogger("dtwo.api.simulation")

router = APIRouter()


# ══════════════════════════════════════════════════════════════════════════════
# Background task — runs synchronously inside ThreadPoolExecutor
# ══════════════════════════════════════════════════════════════════════════════

def _run_simulation_sync(
    run_id: int,
    wave_id: int,
    batching_algo: str,
    routing_algo: str,
    congestion_penalty_weight: float,
    edge_inflation_factor: float,
    rq_tag: str,
    condition_label: str,
) -> None:
    """
    Synchronous simulation task executed inside ThreadPoolExecutor.

    Creates its own SyncSession (not thread-safe to share with async session).
    Updates SimulationRun.status to "completed" or "failed" when done.
    """
    with SyncSessionLocal() as session:
        try:
            # ── Build wave maps ────────────────────────────────────────────────
            was = (
                session.query(WaveAssignment)
                .filter(WaveAssignment.wave_id == wave_id)
                .all()
            )
            if not was:
                raise RuntimeError(f"No WaveAssignments found for wave_id={wave_id}")

            # pick_location_map
            pick_location_map: dict[int, dict[int, str]] = defaultdict(dict)
            operator_id_map:   dict[int, dict[int, int]] = defaultdict(dict)
            quantity_map:      dict[int, dict[int, int]] = defaultdict(dict)

            for wa in was:
                loc_code = wa.location.original_location if wa.location else None
                if loc_code:
                    pick_location_map[wave_id][wa.id] = loc_code
                quantity_map[wave_id][wa.id] = wa.quantity_to_pick
                op_id = 1
                if wa.wave and wa.wave.operator_id is not None:
                    op_id = wa.wave.operator_id
                operator_id_map[wave_id][wa.id] = op_id

            # aisle_segment_map
            segments = session.query(AisleSegment).all()
            aisle_segment_map: dict[str, int] = {seg.label: seg.id for seg in segments}

            # location_aisle_map
            locs = session.query(StorageLocation).all()
            location_aisle_map: dict[str, str] = {
                loc.original_location: loc.original_location.rsplit("-", 1)[0]
                for loc in locs
            }

            # aisle_features_map (one snapshot per wave)
            snapshot = compute_aisle_features_snapshot(
                wave_assignments=was,
                aisle_segment_map=aisle_segment_map,
                historical_blocking_rates={},
                sku_densities={},
                cross_aisle_proximities={},
                time_since_release_s=0.0,
                location_aisle_map=location_aisle_map,
            )
            aisle_features_map = {wave_id: snapshot}

            # ── Build graph ────────────────────────────────────────────────────
            from simulation.warehouse_graph import build_graph
            G = build_graph(session)

            # Load predictor if available
            predictor = None
            if MODEL_PATH.exists():
                from agents.congestion_predictor import CongestionPredictor
                predictor = CongestionPredictor(model_path=MODEL_PATH)

            # Build batches for the single wave
            from agents.batching import (
                form_fcfs_batches,
                form_static_penalty_batches,
                form_posthoc_penalty_batches,
                form_congestion_aware_batches,
            )

            wave_pick_map = pick_location_map.get(wave_id, {})
            wave_op_map   = operator_id_map.get(wave_id, {})
            wa_ids        = list(wave_pick_map.keys())
            wave_qty_map  = quantity_map.get(wave_id, {})

            class _WA:
                def __init__(self, wa_id: int, qty: int, original_location: str) -> None:
                    self.id = wa_id
                    self.quantity_to_pick = qty
                    self.original_location = original_location

            proxy_was = [
                _WA(wa_id, wave_qty_map.get(wa_id, 1), wave_pick_map.get(wa_id, ""))
                for wa_id in wa_ids
            ]

            wave_aisle_features = aisle_features_map.get(wave_id, {}) if aisle_features_map else {}

            if batching_algo == "fcfs":
                batches = form_fcfs_batches(proxy_was)
            elif batching_algo == "static_penalty":
                batches = form_static_penalty_batches(
                    wave_assignments=proxy_was,
                    aisle_features=wave_aisle_features,
                    penalty_weight=congestion_penalty_weight,
                    location_aisle_map=location_aisle_map,
                )
            elif batching_algo == "posthoc_penalty":
                batches = form_posthoc_penalty_batches(
                    wave_assignments=proxy_was,
                    predictor=predictor,
                    aisle_features=wave_aisle_features,
                    location_aisle_map=location_aisle_map,
                ) if predictor else form_fcfs_batches(proxy_was)
            elif batching_algo == "ml_predictive":
                batches = form_congestion_aware_batches(
                    wave_assignments=proxy_was,
                    predictor=predictor,
                    aisle_features=wave_aisle_features,
                    G=G,
                    penalty_weight=congestion_penalty_weight,
                    location_aisle_map=location_aisle_map,
                ) if predictor else form_fcfs_batches(proxy_was)
            else:
                batches = form_fcfs_batches(proxy_was)

            static_feature_dicts = None
            if routing_algo == "congestion_aware" and wave_aisle_features:
                static_feature_dicts = {
                    label: af.to_dict() for label, af in wave_aisle_features.items()
                }

            # Run simulation directly with this run's ID so congestion_logs
            # reference the correct simulation_run_id.
            metrics = run_wave_simulation(
                wave_id=wave_id,
                simulation_run_id=run_id,
                session=session,
                G=G,
                batches=batches,
                pick_location_map=wave_pick_map,
                aisle_segment_map=aisle_segment_map,
                operator_id_map=wave_op_map,
                routing_strategy=routing_algo,
                estimated_wait_time_s=3.0,
                predictor=predictor if routing_algo == "congestion_aware" else None,
                static_feature_dicts=static_feature_dicts,
            )

            # ── Persist metrics ────────────────────────────────────────────────
            _METRIC_UNITS = {
                "fulfillment_time_s":       "seconds",
                "total_travel_cm":          "cm",
                "total_blocks":             "count",
                "congestion_index":         "fraction",
                "labor_utilization":        "fraction",
                "throughput_lines_per_min": "lines_per_min",
                "wave_balance_score":       "fraction",
            }

            for metric_name, unit in _METRIC_UNITS.items():
                if metric_name in metrics:
                    session.add(
                        SimulationMetric(
                            run_id=run_id,
                            metric_name=metric_name,
                            value=float(metrics[metric_name]),
                            unit=unit,
                        )
                    )

            # ── Mark completed ─────────────────────────────────────────────────
            run_row = session.get(SimulationRun, run_id)
            if run_row:
                run_row.status = "completed"
                run_row.finished_at = datetime.now(timezone.utc)
            session.commit()
            logger.info(f"SimulationRun run_id={run_id} completed")

        except Exception as exc:
            logger.exception(f"SimulationRun run_id={run_id} failed: {exc}")
            try:
                run_row = session.get(SimulationRun, run_id)
                if run_row:
                    run_row.status = "failed"
                    run_row.finished_at = datetime.now(timezone.utc)
                session.commit()
            except Exception:
                session.rollback()


# ══════════════════════════════════════════════════════════════════════════════
# Routes
# ══════════════════════════════════════════════════════════════════════════════

@router.post("/run", response_model=SimulationRunResponse, status_code=202)
async def run_simulation(
    req: SimulationRunRequest,
    background_tasks: BackgroundTasks,
    db: AsyncDB,
    graph: CachedGraph,
    predictor: CachedPredictor,
) -> SimulationRunResponse:
    """
    Trigger a new simulation run (non-blocking, HTTP 202).

    Creates a SimulationRun row with status="running" and returns immediately.
    The simulation executes in the background via ThreadPoolExecutor.
    Poll GET /simulation/{run_id}/metrics to check progress.
    """
    run_uuid_str = str(uuid.uuid4())

    # ── Create SimulationRun record (async) ────────────────────────────────────
    run_row = SimulationRun(
        run_uuid=run_uuid_str,
        rq_tag=req.rq_tag,
        condition_label=req.condition_label,
        batching_algo=req.batching_algo,
        routing_algo=req.routing_algo,
        wave_release_strategy="fixed_10min",
        congestion_penalty_weight=req.congestion_penalty_weight,
        dataset="footwear",
        replication_index=1,
        random_seed=1000,
        started_at=datetime.now(timezone.utc),
        status="running",
    )
    db.add(run_row)
    await db.commit()
    await db.refresh(run_row)

    run_id: int = run_row.id  # type: ignore[assignment]

    # ── Launch background simulation (in ThreadPoolExecutor) ───────────────────
    loop = asyncio.get_event_loop()
    executor = getattr(db.bind, "_executor", None)  # fallback; real access via app.state
    # Access executor through the request app state (injected via BackgroundTasks closure)
    background_tasks.add_task(
        _launch_in_executor,
        run_id=run_id,
        wave_id=req.wave_id,
        batching_algo=req.batching_algo,
        routing_algo=req.routing_algo,
        congestion_penalty_weight=req.congestion_penalty_weight,
        edge_inflation_factor=req.edge_inflation_factor,
        rq_tag=req.rq_tag,
        condition_label=req.condition_label,
    )

    return SimulationRunResponse(
        run_id=run_id,
        run_uuid=run_uuid_str,
        status="running",
        wave_id=req.wave_id,
        batching_algo=req.batching_algo,
        routing_algo=req.routing_algo,
    )


async def _launch_in_executor(
    run_id: int,
    wave_id: int,
    batching_algo: str,
    routing_algo: str,
    congestion_penalty_weight: float,
    edge_inflation_factor: float,
    rq_tag: str,
    condition_label: str,
) -> None:
    """Async wrapper that submits the sync simulation to the event loop executor."""
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(
        None,  # uses the default ThreadPoolExecutor (app.state.executor is not accessible here)
        _run_simulation_sync,
        run_id,
        wave_id,
        batching_algo,
        routing_algo,
        congestion_penalty_weight,
        edge_inflation_factor,
        rq_tag,
        condition_label,
    )


@router.get("/{run_id}/results", response_model=SimulationResultResponse)
async def get_simulation_results(
    run_id: int,
    db: AsyncDB,
) -> SimulationResultResponse:
    """
    Return the full results for a simulation run.

    Returns metrics as a dict (empty if still running).
    Returns 404 if run_id not found.
    """
    result = await db.execute(
        select(SimulationRun).where(SimulationRun.id == run_id)
    )
    run_row = result.scalar_one_or_none()

    if run_row is None:
        raise HTTPException(status_code=404, detail=f"SimulationRun run_id={run_id} not found")

    # ── Load metrics ───────────────────────────────────────────────────────────
    metrics: dict[str, float] = {}
    if run_row.status == "completed":
        metric_result = await db.execute(
            select(SimulationMetric).where(SimulationMetric.run_id == run_id)
        )
        metric_rows = metric_result.scalars().all()
        metrics = {m.metric_name: m.value for m in metric_rows}

    created_at_str = (
        run_row.started_at.isoformat() if run_row.started_at else None
    )

    return SimulationResultResponse(
        run_id=run_row.id,
        run_uuid=run_row.run_uuid,
        status=run_row.status,
        wave_id=None,   # wave_id not stored directly on SimulationRun
        batching_algo=run_row.batching_algo,
        routing_algo=run_row.routing_algo,
        congestion_penalty_weight=run_row.congestion_penalty_weight,
        metrics=metrics,
        created_at=created_at_str,
    )


@router.get("/{run_id}/metrics", response_model=SimulationMetricsResponse)
async def get_simulation_metrics(
    run_id: int,
    db: AsyncDB,
) -> SimulationMetricsResponse:
    """
    Return a lightweight metrics list for a simulation run.

    Suitable for polling from the frontend while the simulation is running.
    Returns 404 if run_id not found.
    """
    result = await db.execute(
        select(SimulationRun).where(SimulationRun.id == run_id)
    )
    run_row = result.scalar_one_or_none()

    if run_row is None:
        raise HTTPException(status_code=404, detail=f"SimulationRun run_id={run_id} not found")

    _METRIC_UNITS: dict[str, str] = {
        "fulfillment_time_s":       "seconds",
        "total_travel_cm":          "cm",
        "total_blocks":             "count",
        "congestion_index":         "fraction",
        "labor_utilization":        "fraction",
        "throughput_lines_per_min": "lines_per_min",
        "wave_balance_score":       "fraction",
    }

    metric_summaries: list[MetricSummary] = []
    if run_row.status == "completed":
        metric_result = await db.execute(
            select(SimulationMetric).where(SimulationMetric.run_id == run_id)
        )
        metric_rows = metric_result.scalars().all()
        for m in metric_rows:
            metric_summaries.append(
                MetricSummary(
                    metric_name=m.metric_name,
                    value=m.value,
                    unit=m.unit or _METRIC_UNITS.get(m.metric_name, ""),
                )
            )

    return SimulationMetricsResponse(
        run_id=run_row.id,
        status=run_row.status,
        metrics=metric_summaries,
    )


# ══════════════════════════════════════════════════════════════════════════════
# C4 — GET /simulation/runs?limit=20&status=all
# Paginated list of simulation runs with joined primary metrics.
# Note: path /runs must be registered BEFORE /{run_id}/... to avoid shadowing.
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/runs", response_model=SimulationRunListResponse)
async def list_simulation_runs(
    db: AsyncDB,
    limit: int = Query(default=20, ge=1, le=500, description="Max runs to return"),
    status: str = Query(default="all", description="Filter: all | completed | running | failed | pending"),
    rq_tag: str | None = Query(default=None, description="Filter by rq_tag, e.g. 'RQ1'"),
    condition_label: str | None = Query(default=None, description="Filter by condition_label"),
    has_data: bool = Query(default=False, description="When true, only return runs with congestion_logs"),
) -> SimulationRunListResponse:
    """
    Paginated list of simulation runs with data-availability flags.

    Each item includes has_congestion_data / has_route_data so the frontend
    knows which run_uuids are ready for immediate 3D replay without re-running
    the simulation.  Use has_data=true to filter to replay-ready runs only.
    """
    clauses = []
    params: dict = {"limit": limit}

    if status != "all":
        clauses.append("sr.status = :status")
        params["status"] = status
    if rq_tag:
        clauses.append("sr.rq_tag = :rq_tag")
        params["rq_tag"] = rq_tag
    if condition_label:
        clauses.append("sr.condition_label = :condition_label")
        params["condition_label"] = condition_label
    if has_data:
        clauses.append("clog_counts.clog_count > 0")

    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""

    result = await db.execute(
        text(
            f"""
            SELECT
                sr.run_uuid,
                sr.rq_tag,
                sr.condition_label,
                sr.status,
                sr.started_at,
                sr.finished_at,
                sr.replication_index,
                sr.dataset,
                ft.value                        AS fulfillment_time_s,
                ci.value                        AS congestion_index,
                COALESCE(clog_counts.clog_count,  0) AS clog_count,
                COALESCE(route_counts.route_count, 0) AS route_count
            FROM simulation_runs sr
            LEFT JOIN simulation_metrics ft ON ft.run_id = sr.id
                AND ft.metric_name = 'fulfillment_time_s'
            LEFT JOIN simulation_metrics ci ON ci.run_id = sr.id
                AND ci.metric_name = 'congestion_index'
            LEFT JOIN (
                SELECT simulation_run_id, COUNT(*) AS clog_count
                FROM congestion_logs
                GROUP BY simulation_run_id
            ) clog_counts ON clog_counts.simulation_run_id = sr.id
            LEFT JOIN (
                SELECT simulation_run_id, COUNT(*) AS route_count
                FROM picker_routes
                GROUP BY simulation_run_id
            ) route_counts ON route_counts.simulation_run_id = sr.id
            {where}
            ORDER BY (COALESCE(route_counts.route_count, 0) > 0) DESC,
                     sr.started_at DESC NULLS LAST
            LIMIT :limit
            """
        ),
        params,
    )
    rows = result.fetchall()

    # Total count (without LIMIT)
    count_result = await db.execute(
        text(
            f"""
            SELECT COUNT(*)
            FROM simulation_runs sr
            LEFT JOIN (
                SELECT simulation_run_id, COUNT(*) AS clog_count
                FROM congestion_logs GROUP BY simulation_run_id
            ) clog_counts ON clog_counts.simulation_run_id = sr.id
            {where}
            """
        ),
        {k: v for k, v in params.items() if k != "limit"},
    )
    total = int(count_result.scalar() or 0)

    runs = [
        SimulationRunListItem(
            run_uuid=str(r[0]),
            rq_tag=str(r[1]),
            condition_label=str(r[2]) if r[2] else None,
            status=str(r[3]),
            started_at=r[4].isoformat() if r[4] else None,
            finished_at=r[5].isoformat() if r[5] else None,
            replication_index=int(r[6]),
            dataset=str(r[7]),
            fulfillment_time_s=float(r[8]) if r[8] is not None else None,
            congestion_index=float(r[9]) if r[9] is not None else None,
            has_congestion_data=int(r[10]) > 0,
            has_route_data=int(r[11]) > 0,
            congestion_log_count=int(r[10]),
            route_waypoint_count=int(r[11]),
        )
        for r in rows
    ]

    return SimulationRunListResponse(total=total, runs=runs)


# ══════════════════════════════════════════════════════════════════════════════
# GET /simulation/runs/demo
# Returns the best pre-run UUID for immediate 3D replay.
# Picks the completed run with the most congestion_logs (most data-rich).
# Registered BEFORE /runs/{run_uuid}/metrics to avoid route shadowing.
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/runs/demo", response_model=DemoRunResponse)
async def get_demo_run(
    db: AsyncDB,
    rq_tag: str = Query(default="RQ1", description="Prefer runs with this rq_tag"),
    condition_label: str | None = Query(default=None, description="Prefer this condition_label"),
) -> DemoRunResponse:
    """
    Return the best pre-run simulation UUID for 3D replay — no simulation needed.

    Selects the completed run that has the most congestion_logs for the requested
    rq_tag (and optionally condition_label).  Falls back to any completed run
    with data if no match for the requested tag.
    """
    params: dict = {"rq_tag": rq_tag}
    preferred_clause = "AND sr.rq_tag = :rq_tag"
    if condition_label:
        preferred_clause += " AND sr.condition_label = :condition_label"
        params["condition_label"] = condition_label

    row = (await db.execute(
        text(
            f"""
            SELECT
                sr.run_uuid,
                sr.rq_tag,
                sr.condition_label,
                sr.replication_index,
                COUNT(cl.id)  AS clog_count,
                COALESCE((SELECT COUNT(*) FROM picker_routes pr
                           WHERE pr.simulation_run_id = sr.id), 0) AS route_count,
                ft.value      AS fulfillment_time_s,
                ci.value      AS congestion_index
            FROM simulation_runs sr
            JOIN congestion_logs cl ON cl.simulation_run_id = sr.id
            LEFT JOIN simulation_metrics ft ON ft.run_id = sr.id
                AND ft.metric_name = 'fulfillment_time_s'
            LEFT JOIN simulation_metrics ci ON ci.run_id = sr.id
                AND ci.metric_name = 'congestion_index'
            WHERE sr.status = 'completed'
              {preferred_clause}
            GROUP BY sr.id, ft.value, ci.value
            ORDER BY (COALESCE((SELECT COUNT(*) FROM picker_routes pr2
                       WHERE pr2.simulation_run_id = sr.id), 0) > 0) DESC,
                     clog_count DESC
            LIMIT 1
            """
        ),
        params,
    )).fetchone()

    if row is None:
        # Fallback: any completed run with data
        row = (await db.execute(
            text(
                """
                SELECT
                    sr.run_uuid,
                    sr.rq_tag,
                    sr.condition_label,
                    sr.replication_index,
                    COUNT(cl.id)  AS clog_count,
                    COALESCE((SELECT COUNT(*) FROM picker_routes pr
                               WHERE pr.simulation_run_id = sr.id), 0) AS route_count,
                    ft.value      AS fulfillment_time_s,
                    ci.value      AS congestion_index
                FROM simulation_runs sr
                JOIN congestion_logs cl ON cl.simulation_run_id = sr.id
                LEFT JOIN simulation_metrics ft ON ft.run_id = sr.id
                    AND ft.metric_name = 'fulfillment_time_s'
                LEFT JOIN simulation_metrics ci ON ci.run_id = sr.id
                    AND ci.metric_name = 'congestion_index'
                WHERE sr.status = 'completed'
                GROUP BY sr.id, ft.value, ci.value
                ORDER BY (COALESCE((SELECT COUNT(*) FROM picker_routes pr2
                           WHERE pr2.simulation_run_id = sr.id), 0) > 0) DESC,
                         clog_count DESC
                LIMIT 1
                """
            ),
        )).fetchone()

    if row is None:
        raise HTTPException(
            status_code=404,
            detail="No completed simulation runs with congestion data found. Run a simulation first.",
        )

    return DemoRunResponse(
        run_uuid=str(row[0]),
        rq_tag=str(row[1]),
        condition_label=str(row[2]) if row[2] else None,
        replication_index=int(row[3]),
        congestion_log_count=int(row[4]),
        route_waypoint_count=int(row[5]),
        fulfillment_time_s=float(row[6]) if row[6] is not None else None,
        congestion_index=float(row[7]) if row[7] is not None else None,
    )


# ══════════════════════════════════════════════════════════════════════════════
# C5 — GET /simulation/runs/{run_uuid}/metrics
# 6-metric dict for a specific run, accessed by UUID string.
# Distinct from GET /{run_id}/metrics (int ID) — no route conflict in FastAPI
# because {run_id} is typed as int and rejects UUID strings automatically.
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/runs/{run_uuid}/metrics", response_model=RunMetricsResponse)
async def get_run_metrics_by_uuid(
    run_uuid: str,
    db: AsyncDB,
) -> RunMetricsResponse:
    """
    Return the 6 primary metrics for a simulation run, identified by UUID.

    Converts throughput from lines_per_min to lines_per_hour for the response.
    Returns 404 if the run_uuid is not found.
    """
    result = await db.execute(
        text(
            """
            SELECT sm.metric_name, sm.value
            FROM simulation_metrics sm
            JOIN simulation_runs sr ON sm.run_id = sr.id
            WHERE sr.run_uuid = :uuid
            """
        ),
        {"uuid": run_uuid},
    )
    rows = result.fetchall()

    if not rows:
        # Verify the run exists before returning empty metrics
        run_check = await db.execute(
            text("SELECT id FROM simulation_runs WHERE run_uuid = :uuid"),
            {"uuid": run_uuid},
        )
        if run_check.scalar_one_or_none() is None:
            raise HTTPException(status_code=404, detail=f"run_uuid '{run_uuid}' not found")

    metric_map: dict[str, float] = {str(r[0]): float(r[1]) for r in rows}

    # Convert throughput: lines_per_min → lines_per_hour
    tpm = metric_map.get("throughput_lines_per_min")
    tph = (tpm * 60.0) if tpm is not None else None

    return RunMetricsResponse(
        fulfillment_time_s=metric_map.get("fulfillment_time_s"),
        travel_distance_cm=metric_map.get("total_travel_cm"),
        congestion_index=metric_map.get("congestion_index"),
        labor_utilization=metric_map.get("labor_utilization"),
        throughput_lines_per_hour=tph,
        wave_balance_score=metric_map.get("wave_balance_score"),
    )
