"""
DTWO API — Unit Tests for Route Layer (S10)
=============================================
6 async unit tests using httpx.AsyncClient + FastAPI ASGI transport.

No live database or Docker required — heavy dependencies (psycopg, shap,
db.session engine creation) are stubbed out at sys.modules level before
any project imports occur.

Tests:
  1. test_health_ping_returns_ok
  2. test_health_services_db_unavailable
  3. test_simulate_run_returns_202
  4. test_simulate_results_404_unknown_id
  5. test_optimizer_route_s_shape
  6. test_warehouse_graph_503_when_unavailable

Run (from project/codebase/):
    pytest tests/unit/test_api_routes.py -v
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

# ── Ensure project root on sys.path FIRST ─────────────────────────────────────
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

# ── DATABASE_URL must be set before db.session is imported ────────────────────
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://test:test@localhost/test")

# ── Stub psycopg (requires libpq C library unavailable in sandbox) ────────────
# This must happen before any SQLAlchemy engine is created.
_psycopg_stub = MagicMock()
for _mod in [
    "psycopg", "psycopg.rows", "psycopg.pq", "psycopg_c", "psycopg_binary",
]:
    sys.modules.setdefault(_mod, _psycopg_stub)

# ── Stub shap (heavy ML library, not needed for route unit tests) ─────────────
sys.modules.setdefault("shap", MagicMock())

# ── Stub db.session at module level to avoid engine creation ──────────────────
# We provide only the symbols that route modules import from db.session.
_mock_async_session_local = MagicMock()
_mock_sync_session_local  = MagicMock()

async def _stub_get_async_session():
    """Default async session stub — yields a MagicMock."""
    mock_db = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalar_one_or_none = MagicMock(return_value=None)
    mock_result.scalars = MagicMock(return_value=MagicMock(all=MagicMock(return_value=[])))
    mock_db.execute = AsyncMock(return_value=mock_result)
    yield mock_db

_db_session_stub = MagicMock()
_db_session_stub.AsyncSessionLocal    = _mock_async_session_local
_db_session_stub.SyncSessionLocal     = _mock_sync_session_local
_db_session_stub.get_async_session    = _stub_get_async_session
sys.modules["db.session"] = _db_session_stub

# ── Stub db.base (Base class for ORM models) ──────────────────────────────────
_db_base_stub = MagicMock()
sys.modules.setdefault("db.base", _db_base_stub)

# ── Stub db.models — prevents SQLAlchemy mapper from running against a MagicMock
# base class, which would cause InstrumentedAttribute descriptors to fail.
# All ORM classes become plain MagicMocks; tests that need specific behaviour
# set attributes directly (e.g. run_row.id = 42 in test_simulate_run_returns_202).
_db_models_stub = MagicMock()
sys.modules["db.models"] = _db_models_stub

import pytest


# ══════════════════════════════════════════════════════════════════════════════
# Test 1 — GET /health/ping → 200, {"status": "ok"}
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_health_ping_returns_ok():
    """GET /health/ping must return 200 with status='ok'."""
    from httpx import ASGITransport, AsyncClient
    from api.routes.health import router as health_router
    from fastapi import FastAPI

    app = FastAPI()
    app.include_router(health_router, prefix="/health")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/health/ping")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"


# ══════════════════════════════════════════════════════════════════════════════
# Test 2 — GET /health/services with DB unavailable
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_health_services_db_unavailable():
    """
    When the DB raises on connect, GET /health/services must return:
      - database.status == "unavailable"
      - overall == "unavailable"
    """
    from httpx import ASGITransport, AsyncClient
    from fastapi import FastAPI
    from api.routes import health

    app = FastAPI()
    app.state.graph     = MagicMock()
    app.state.graph.number_of_nodes = MagicMock(return_value=100)
    app.state.graph.number_of_edges = MagicMock(return_value=200)
    app.state.predictor = MagicMock()
    app.include_router(health.router, prefix="/health")

    # AsyncSessionLocal context manager raises on __aenter__
    mock_session_ctx = MagicMock()
    mock_session_ctx.__aenter__ = AsyncMock(
        side_effect=Exception("DB connection refused")
    )
    mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

    with patch("api.routes.health.AsyncSessionLocal", return_value=mock_session_ctx):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/health/services")

    assert response.status_code == 200
    body = response.json()

    db_svc = next(s for s in body["services"] if s["name"] == "database")
    assert db_svc["status"] == "unavailable"
    assert body["overall"] == "unavailable"


# ══════════════════════════════════════════════════════════════════════════════
# Test 3 — POST /simulation/run → 202, run_id present, status=="running"
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_simulate_run_returns_202():
    """
    POST /simulation/run must return HTTP 202 immediately with
    run_id (int) and status == "running".
    """
    from httpx import ASGITransport, AsyncClient
    from fastapi import FastAPI
    from api.routes import simulation as sim_module
    from db.session import get_async_session

    app = FastAPI()
    app.state.graph     = MagicMock()
    app.state.predictor = MagicMock()

    # Mock async DB session: add/commit/refresh succeed
    async def _fake_refresh(obj):
        obj.id = 42

    mock_db = AsyncMock()
    mock_db.add    = MagicMock()
    mock_db.commit = AsyncMock()
    mock_db.refresh = _fake_refresh

    async def _fake_get_session():
        yield mock_db

    # Use FastAPI dependency_overrides (the correct testing pattern)
    app.dependency_overrides[get_async_session] = _fake_get_session
    app.include_router(sim_module.router, prefix="/simulation")

    with patch("api.routes.simulation._launch_in_executor", AsyncMock()):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/simulation/run",
                json={
                    "wave_id": 1,
                    "batching_algo": "fcfs",
                    "routing_algo": "s_shape",
                },
            )

    assert response.status_code == 202
    body = response.json()
    assert "run_id" in body
    assert body["status"] == "running"
    assert body["batching_algo"] == "fcfs"
    assert body["routing_algo"] == "s_shape"


# ══════════════════════════════════════════════════════════════════════════════
# Test 4 — GET /simulation/999999/results → 404
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_simulate_results_404_unknown_id():
    """GET /simulation/{run_id}/results with unknown run_id must return 404."""
    from httpx import ASGITransport, AsyncClient
    from fastapi import FastAPI
    from api.routes import simulation as sim_module
    from db.session import get_async_session

    app = FastAPI()
    app.state.graph     = None
    app.state.predictor = None

    # DB returns None for the SELECT → run not found → 404
    mock_result = MagicMock()
    mock_result.scalar_one_or_none = MagicMock(return_value=None)

    mock_db = AsyncMock()
    mock_db.execute = AsyncMock(return_value=mock_result)

    async def _fake_get_session():
        yield mock_db

    # Use FastAPI dependency_overrides
    app.dependency_overrides[get_async_session] = _fake_get_session
    app.include_router(sim_module.router, prefix="/simulation")

    # Patch `select` in the simulation module so SQLAlchemy doesn't try to
    # build a real query with a MagicMock ORM class (db.models is stubbed).
    mock_select = MagicMock(return_value=MagicMock())
    with patch("api.routes.simulation.select", mock_select):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/simulation/999999/results")

    assert response.status_code == 404


# ══════════════════════════════════════════════════════════════════════════════
# Test 5 — POST /optimizer/route with s_shape returns all locations
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_optimizer_route_s_shape():
    """
    POST /optimizer/route with 3 locations and routing_algo='s_shape' must:
      - return 200
      - route must contain all 3 original_location values exactly once
      - n_picks == 3
    """
    from httpx import ASGITransport, AsyncClient
    from fastapi import FastAPI
    from api.routes import optimizer as opt_module

    app = FastAPI()
    app.state.graph     = None
    app.state.predictor = None
    app.include_router(opt_module.router, prefix="/optimizer")

    locations = [
        {"original_location": "A-01-003", "x_cm": 100.0, "y_cm": 300.0},
        {"original_location": "B-02-005", "x_cm": 200.0, "y_cm": 500.0},
        {"original_location": "A-01-001", "x_cm": 100.0, "y_cm": 100.0},
    ]

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/optimizer/route",
            json={"locations": locations, "routing_algo": "s_shape"},
        )

    assert response.status_code == 200
    body = response.json()

    assert body["routing_algo"] == "s_shape"
    assert body["n_picks"] == 3
    assert set(body["route"]) == {loc["original_location"] for loc in locations}, (
        "Route must contain all 3 locations exactly once"
    )


# ══════════════════════════════════════════════════════════════════════════════
# Test 6 — GET /warehouse/graph → 503 when graph is None
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_warehouse_graph_503_when_unavailable():
    """
    GET /warehouse/graph must return HTTP 503 when app.state.graph is None.
    """
    from httpx import ASGITransport, AsyncClient
    from fastapi import FastAPI
    from api.routes import warehouse as wh_module

    app = FastAPI()
    app.state.graph = None   # ← graph not loaded

    app.include_router(wh_module.router, prefix="/warehouse")

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/warehouse/graph")

    assert response.status_code == 503
    body = response.json()
    assert "unavailable" in body["detail"].lower()
