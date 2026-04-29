"""
DTWO API — Shared FastAPI Dependencies (S10)
============================================
Typed Annotated shortcuts for route signatures.

  AsyncDB          — yields AsyncSession (per-request)
  CachedGraph      — returns app.state.graph (loaded at startup)
  CachedPredictor  — returns app.state.predictor (loaded at startup)

Usage in a route:
    @router.get("/example")
    async def route(db: AsyncDB, graph: CachedGraph, predictor: CachedPredictor):
        ...
"""
from __future__ import annotations

from typing import Annotated

import networkx as nx
from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from agents.congestion_predictor import CongestionPredictor
from db.session import get_async_session


# ── Async DB session ───────────────────────────────────────────────────────────

AsyncDB = Annotated[AsyncSession, Depends(get_async_session)]


# ── Warehouse graph (loaded at lifespan startup) ───────────────────────────────

def get_graph(request: Request) -> nx.Graph | None:
    """Return the cached warehouse graph from app.state, or None if unavailable."""
    return getattr(request.app.state, "graph", None)


CachedGraph = Annotated[nx.Graph | None, Depends(get_graph)]


# ── GBT congestion predictor (loaded at lifespan startup) ─────────────────────

def get_predictor(request: Request) -> CongestionPredictor | None:
    """Return the cached GBT predictor from app.state, or None if unavailable."""
    return getattr(request.app.state, "predictor", None)


CachedPredictor = Annotated[CongestionPredictor | None, Depends(get_predictor)]


# ── ThreadPoolExecutor (created at lifespan startup) ──────────────────────────

def get_executor(request: Request):
    """Return the shared ThreadPoolExecutor for SimPy simulation calls."""
    return getattr(request.app.state, "executor", None)
