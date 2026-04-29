"""
DTWO API — Optimizer Routes (S10)
====================================
POST /optimizer/batch   — run batching algorithm on a wave
POST /optimizer/route   — compute pick route for a list of locations
"""
from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from agents.batching import (
    AisleFeatures,
    compute_aisle_features_snapshot,
    form_congestion_aware_batches,
    form_fcfs_batches,
    form_posthoc_penalty_batches,
    form_static_penalty_batches,
)
from agents.routing import PickLocation, largest_gap_route, s_shape_route
from api.deps import AsyncDB, CachedGraph, CachedPredictor
from api.schemas import BatchRequest, BatchResponse, RouteRequest, RouteResponse
from db.models import AisleSegment, StorageLocation, WaveAssignment

router = APIRouter()


# ── POST /optimizer/batch ──────────────────────────────────────────────────────

@router.post("/batch", response_model=BatchResponse)
async def optimizer_batch(
    req: BatchRequest,
    db: AsyncDB,
    graph: CachedGraph,
    predictor: CachedPredictor,
) -> BatchResponse:
    """
    Run the selected batching algorithm on a wave and return the batch structure.

    For 'posthoc_penalty' and 'ml_predictive', requires the GBT predictor to be
    loaded (returns HTTP 503 if unavailable).

    Batching is fast (< 200 ms for n ≤ 200 WAs) so runs synchronously in the
    async route handler without a ThreadPoolExecutor.
    """
    # ── Guard: predictor required for ML conditions ────────────────────────────
    if req.batching_algo in {"posthoc_penalty", "ml_predictive"} and predictor is None:
        raise HTTPException(
            status_code=503,
            detail=(
                "GBT predictor not loaded — restart the server with "
                "data/models/gbt_predictor.pkl present"
            ),
        )

    # ── Load WaveAssignments ───────────────────────────────────────────────────
    result = await db.execute(
        select(WaveAssignment).where(WaveAssignment.wave_id == req.wave_id)
    )
    was = result.scalars().all()

    if not was:
        raise HTTPException(
            status_code=404,
            detail=f"No WaveAssignment rows found for wave_id={req.wave_id}",
        )

    # ── Build aisle maps ───────────────────────────────────────────────────────
    # aisle_segment_map: aisle_label → segment_id
    seg_result = await db.execute(select(AisleSegment))
    segments = seg_result.scalars().all()
    aisle_segment_map: dict[str, int] = {seg.label: seg.id for seg in segments}

    # location_aisle_map: original_location → aisle_label
    loc_result = await db.execute(select(StorageLocation))
    locs = loc_result.scalars().all()
    location_aisle_map: dict[str, str] = {
        loc.original_location: loc.original_location.rsplit("-", 1)[0]
        for loc in locs
    }

    # ── Build AisleFeatures snapshot ──────────────────────────────────────────
    aisle_features: dict[str, AisleFeatures] = compute_aisle_features_snapshot(
        wave_assignments=was,
        aisle_segment_map=aisle_segment_map,
        historical_blocking_rates={},
        sku_densities={},
        cross_aisle_proximities={},
        time_since_release_s=0.0,
        location_aisle_map=location_aisle_map,
    )

    # ── Dispatch batching ──────────────────────────────────────────────────────
    t0 = time.perf_counter()

    if req.batching_algo == "fcfs":
        batches = form_fcfs_batches(list(was))

    elif req.batching_algo == "static_penalty":
        batches = form_static_penalty_batches(
            was=list(was),
            aisle_features=aisle_features,
            penalty_weight=req.congestion_penalty_weight,
            location_aisle_map=location_aisle_map,
        )

    elif req.batching_algo == "posthoc_penalty":
        batches = form_posthoc_penalty_batches(
            was=list(was),
            predictor=predictor,
            aisle_features=aisle_features,
            location_aisle_map=location_aisle_map,
        )

    else:  # ml_predictive
        batches = form_congestion_aware_batches(
            was=list(was),
            predictor=predictor,
            aisle_features=aisle_features,
            G=graph,
            penalty_weight=req.congestion_penalty_weight,
            location_aisle_map=location_aisle_map,
        )

    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    # ── Serialise batches ──────────────────────────────────────────────────────
    batch_dicts = []
    for idx, batch in enumerate(batches):
        batch_dicts.append(
            {
                "batch_idx": idx,
                "wa_ids": list(batch.wave_assignment_ids),
                "total_qty": batch.total_quantity,
            }
        )

    return BatchResponse(
        wave_id=req.wave_id,
        batching_algo=req.batching_algo,
        n_batches=len(batches),
        batches=batch_dicts,
        elapsed_ms=round(elapsed_ms, 2),
    )


# ── POST /optimizer/route ──────────────────────────────────────────────────────

@router.post("/route", response_model=RouteResponse)
async def optimizer_route(req: RouteRequest) -> RouteResponse:
    """
    Compute a pick route for a list of locations.

    Pure CPU computation — no DB access, no executor needed.
    Response time target: < 5 ms.
    """
    if not req.locations:
        raise HTTPException(
            status_code=422,
            detail="locations list must not be empty",
        )

    # ── Build PickLocation objects ─────────────────────────────────────────────
    pick_locs: list[PickLocation] = []
    for entry in req.locations:
        try:
            pick_locs.append(
                PickLocation(
                    original_location=str(entry["original_location"]),
                    x_cm=float(entry.get("x_cm", 0.0)),
                    y_cm=float(entry.get("y_cm", 0.0)),
                )
            )
        except KeyError as exc:
            raise HTTPException(
                status_code=422,
                detail=f"Each location entry must have 'original_location'; missing key: {exc}",
            )

    # ── Dispatch routing ───────────────────────────────────────────────────────
    t0 = time.perf_counter()

    if req.routing_algo == "largest_gap":
        route_locs = largest_gap_route(pick_locs)
    else:  # s_shape (default)
        route_locs = s_shape_route(pick_locs)

    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    # route_locs is already list[str] (original_location strings)
    return RouteResponse(
        routing_algo=req.routing_algo,
        route=route_locs,
        n_picks=len(route_locs),
        elapsed_ms=round(elapsed_ms, 3),
    )
