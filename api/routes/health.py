"""
DTWO API — Health Routes (S10)
================================
GET /health/ping   — liveness probe (replaces the old stub /health)
GET /health/services — dependency health check (DB, graph, predictor, engine)
"""
from __future__ import annotations

from fastapi import APIRouter, Request
from sqlalchemy import text

from api.schemas import HealthServiceStatus, HealthServicesResponse
from db.session import AsyncSessionLocal

router = APIRouter()


@router.get("/ping")
async def health_ping():
    """Liveness probe — always returns 200 if the process is running."""
    return {"status": "ok", "service": "dtwo-api", "version": "1.0.0"}


@router.get("/services", response_model=HealthServicesResponse)
async def health_services(request: Request) -> HealthServicesResponse:
    """
    Dependency health check.

    Checks:
      - database    : executes SELECT 1 via async engine
      - warehouse_graph : app.state.graph is not None
      - gbt_predictor   : app.state.predictor is not None
      - simulation_engine : always "ok" (SimPy is in-process)
    """
    services: list[HealthServiceStatus] = []

    # ── 1. Database ────────────────────────────────────────────────────────────
    try:
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
        services.append(HealthServiceStatus(name="database", status="ok"))
    except Exception as exc:
        services.append(
            HealthServiceStatus(
                name="database",
                status="unavailable",
                detail=str(exc)[:200],
            )
        )

    # ── 2. Warehouse graph ────────────────────────────────────────────────────
    graph = getattr(request.app.state, "graph", None)
    if graph is not None:
        services.append(
            HealthServiceStatus(
                name="warehouse_graph",
                status="ok",
                detail=f"{graph.number_of_nodes()} nodes, {graph.number_of_edges()} edges",
            )
        )
    else:
        services.append(
            HealthServiceStatus(
                name="warehouse_graph",
                status="unavailable",
                detail="Graph not loaded — check NAV_CSV path and restart",
            )
        )

    # ── 3. GBT predictor ──────────────────────────────────────────────────────
    predictor = getattr(request.app.state, "predictor", None)
    if predictor is not None:
        services.append(
            HealthServiceStatus(name="gbt_predictor", status="ok")
        )
    else:
        services.append(
            HealthServiceStatus(
                name="gbt_predictor",
                status="unavailable",
                detail="Predictor not loaded — check data/models/gbt_predictor.pkl",
            )
        )

    # ── 4. Simulation engine ──────────────────────────────────────────────────
    services.append(
        HealthServiceStatus(
            name="simulation_engine",
            status="ok",
            detail="SimPy in-process (synchronous, ThreadPoolExecutor)",
        )
    )

    # ── Overall status ─────────────────────────────────────────────────────────
    statuses = {s.status for s in services}
    db_status = next(s.status for s in services if s.name == "database")

    if db_status == "unavailable":
        overall = "unavailable"
    elif "unavailable" in statuses or "degraded" in statuses:
        overall = "degraded"
    else:
        overall = "ok"

    return HealthServicesResponse(overall=overall, services=services)
