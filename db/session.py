"""
DTWO Database Session Factories
================================
Dual-engine setup using psycopg3 (psycopg[binary]>=3.3.2).
Same DATABASE_URL works for both sync and async with psycopg3.
DO NOT use asyncpg — it has been removed from this project at S02.

DATABASE_URL is resolved by config.py (pydantic-settings, S12).
Priority: shell env var > .env.local > .env > pydantic default.
"""
from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session, sessionmaker

from config import settings
from db.base import Base  # noqa: F401

DATABASE_URL: str = settings.database_url
# Must be: postgresql+psycopg://user:password@host:5432/db
# psycopg3 selects sync or async dialect automatically

# ── Async engine — FastAPI endpoints ──────────────────────
async_engine = create_async_engine(
    DATABASE_URL,
    echo=False,
    pool_size=5,
    max_overflow=10,
    pool_pre_ping=True,
)

AsyncSessionLocal: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=async_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)

# ── Sync engine — Alembic migrations, ingestion scripts ───
sync_engine = create_engine(
    DATABASE_URL,
    echo=False,
    pool_size=5,
    max_overflow=10,
    pool_pre_ping=True,
)

SyncSessionLocal: sessionmaker[Session] = sessionmaker(
    bind=sync_engine,
    class_=Session,
    expire_on_commit=False,
    autoflush=False,
)


# ── FastAPI async dependency ───────────────────────────────
async def get_async_session() -> AsyncSession:
    """
    Yield an AsyncSession for use in FastAPI route dependencies.
    Usage:
        @app.get("/example")
        async def route(db: AsyncSession = Depends(get_async_session)):
            ...
    """
    async with AsyncSessionLocal() as session:
        yield session


# ── Sync context manager for scripts ──────────────────────
def get_sync_session() -> Session:
    """
    Return a sync Session for ingestion scripts and Alembic.
    Caller is responsible for commit/rollback/close.
    Usage:
        with get_sync_session() as session:
            session.add(obj)
            session.commit()
    """
    return SyncSessionLocal()
