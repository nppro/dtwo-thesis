"""
DTWO FastAPI Application — S10
================================
Lifespan-managed resources:
  - Warehouse graph       (app.state.graph)
  - GBT congestion predictor (app.state.predictor)
  - ThreadPoolExecutor    (app.state.executor)  ← SimPy is synchronous

Routers:
  /health      — liveness + dependency health
  /simulation  — trigger run, poll results/metrics
  /optimizer   — batching and routing optimizers
  /warehouse   — graph inspection and congestion heatmap

Usage:
    uvicorn api.main:app --reload --host 0.0.0.0 --port 8000
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from agents.congestion_predictor import CongestionPredictor
from db.session import SyncSessionLocal
from simulation.warehouse_graph import build_graph

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(name)s  %(levelname)s  %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("dtwo.api")

# ── Paths ──────────────────────────────────────────────────────────────────────
NAV_CSV    = Path(__file__).resolve().parents[2] / \
             "datasets/footwear_warehouse/Support_Points_Navigation.csv"
MODEL_PATH = Path(__file__).resolve().parent / "data/models/gbt_predictor.pkl"


# ══════════════════════════════════════════════════════════════════════════════
# Lifespan — load shared resources once at startup
# ══════════════════════════════════════════════════════════════════════════════

@asynccontextmanager
async def lifespan(app: FastAPI):
    # ── Startup ────────────────────────────────────────────────────────────────
    logger.info("DTWO API starting up …")

    # ThreadPoolExecutor for SimPy (synchronous) calls
    app.state.executor = ThreadPoolExecutor(max_workers=4)
    logger.info("ThreadPoolExecutor created (max_workers=4)")

    # Warehouse graph
    try:
        with SyncSessionLocal() as session:
            app.state.graph = build_graph(session, NAV_CSV)
        logger.info(
            f"Warehouse graph loaded: "
            f"{app.state.graph.number_of_nodes()} nodes, "
            f"{app.state.graph.number_of_edges()} edges"
        )
    except Exception as exc:
        logger.warning(f"Warehouse graph unavailable at startup: {exc}")
        app.state.graph = None

    # GBT congestion predictor
    try:
        app.state.predictor = CongestionPredictor(model_path=MODEL_PATH)
        logger.info("GBT predictor loaded")
    except Exception as exc:
        logger.warning(f"GBT predictor unavailable at startup: {exc}")
        app.state.predictor = None

    yield

    # ── Shutdown ───────────────────────────────────────────────────────────────
    logger.info("DTWO API shutting down …")
    app.state.executor.shutdown(wait=False)
    logger.info("ThreadPoolExecutor shut down")


# ══════════════════════════════════════════════════════════════════════════════
# App
# ══════════════════════════════════════════════════════════════════════════════

app = FastAPI(
    title="DTWO API",
    version="1.0.0",
    description=(
        "Digital-Twin Warehouse Optimization — REST API\n\n"
        "Exposes order batching, picker routing, and congestion-aware "
        "fulfillment as REST endpoints backed by a SimPy discrete-event "
        "simulation and a GBT congestion predictor."
    ),
    lifespan=lifespan,
)

# ── CORS (allow all origins for thesis single-VM deployment) ──────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Routers ────────────────────────────────────────────────────────────────────
from api.routes import health, optimizer, simulation, warehouse  # noqa: E402

app.include_router(health.router,     prefix="/health",     tags=["health"])
app.include_router(simulation.router, prefix="/simulation", tags=["simulation"])
app.include_router(optimizer.router,  prefix="/optimizer",  tags=["optimizer"])
app.include_router(warehouse.router,  prefix="/warehouse",  tags=["warehouse"])


# ── Root redirect hint ─────────────────────────────────────────────────────────
@app.get("/", include_in_schema=False)
async def root():
    return {
        "service": "dtwo-api",
        "version": "1.0.0",
        "docs": "/docs",
        "health": "/health/ping",
    }
