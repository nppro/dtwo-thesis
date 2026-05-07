"""
DTWO API — WebSocket handler for live simulation state (Layer 2 streaming, S16)
================================================================================
Connect: ws://{host}/api/warehouse/ws

Client → Server messages:
    {"type": "subscribe_wave", "wave_id": 42}
    {"type": "unsubscribe"}

Server → Client messages:
    {"type": "cell_update",       "wave_id": 42, "updates": [...]}
    {"type": "picker_position",   "operator_code": "Operator_01", "x": ..., "y": ..., "z_level": 1}
    {"type": "congestion_update", "aisle_label": "aisle-18", "congestion_index": 0.72}

See S16 §4.2 for full protocol spec.

NOTE: AsyncDB (FastAPI Depends) is intentionally NOT used as a WebSocket
parameter — holding a DB session for the full connection lifetime would exhaust
the pool (pool_size=5, max_overflow=10) under concurrent connections.
Instead, sessions are acquired only for the initial snapshot query and released
immediately via async with AsyncSessionLocal().
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import text

from db.session import AsyncSessionLocal

router = APIRouter()
logger = logging.getLogger("dtwo.ws")

# Active subscriber map: {wave_id: set[WebSocket]}
_subscribers: dict[int, set[WebSocket]] = {}


@router.websocket("/ws")
async def warehouse_ws(websocket: WebSocket) -> None:
    """
    WebSocket endpoint for live Layer 2 updates.

    Client subscribes to a wave; server pushes cell_update / picker_position /
    congestion_update messages as simulation state changes.

    On subscribe_wave:
      1. Previous wave subscription is dropped.
      2. Client is registered in _subscribers[wave_id].
      3. An initial cell_update snapshot is sent (all 2,292 locations).

    The connection is kept alive by a 60-second receive timeout.
    Timeout or WebSocketDisconnect both clean up the subscription.
    """
    await websocket.accept()
    subscribed_wave: int | None = None
    logger.info("WS client connected from %s", websocket.client)

    try:
        while True:
            try:
                raw = await asyncio.wait_for(
                    websocket.receive_text(), timeout=60.0
                )
            except asyncio.TimeoutError:
                # Send a ping-style keepalive; client can ignore it
                await websocket.send_text(json.dumps({"type": "ping"}))
                continue

            try:
                msg: dict[str, Any] = json.loads(raw)
            except json.JSONDecodeError:
                logger.warning("WS received invalid JSON: %r", raw[:200])
                continue

            msg_type = msg.get("type")

            if msg_type == "subscribe_wave":
                wave_id = int(msg["wave_id"])

                # Drop previous subscription
                if subscribed_wave is not None:
                    _subscribers.get(subscribed_wave, set()).discard(websocket)

                # Register new subscription
                subscribed_wave = wave_id
                _subscribers.setdefault(wave_id, set()).add(websocket)
                logger.info("WS client subscribed to wave_id=%d", wave_id)

                # Send initial snapshot (session acquired + released immediately)
                async with AsyncSessionLocal() as db:
                    snapshot = await _build_status_snapshot(db, wave_id)
                await websocket.send_text(json.dumps(snapshot))

            elif msg_type == "unsubscribe":
                if subscribed_wave is not None:
                    _subscribers.get(subscribed_wave, set()).discard(websocket)
                    logger.info(
                        "WS client unsubscribed from wave_id=%d", subscribed_wave
                    )
                    subscribed_wave = None

            else:
                logger.debug("WS unknown message type: %r", msg_type)

    except WebSocketDisconnect:
        logger.info("WS client disconnected (wave_id=%s)", subscribed_wave)
    except Exception as exc:
        logger.exception("WS unexpected error: %s", exc)
    finally:
        if subscribed_wave is not None:
            _subscribers.get(subscribed_wave, set()).discard(websocket)


# ── Outbound broadcast helpers (called by simulation engine) ─────────────────

async def broadcast_cell_update(wave_id: int, updates: list[dict]) -> None:
    """
    Push occupancy changes to all subscribers of wave_id.

    Called by the simulation engine after each pick event:
        from api.routes.ws import broadcast_cell_update
        asyncio.create_task(broadcast_cell_update(wave_id, updates))

    updates format: [{"loc_id": "K-18-11", "status": "occupied"}, ...]
    Dead sockets are pruned from _subscribers automatically.
    """
    sockets = _subscribers.get(wave_id, set())
    if not sockets:
        return

    payload = json.dumps({
        "type":    "cell_update",
        "wave_id": wave_id,
        "updates": updates,
    })
    dead: set[WebSocket] = set()
    for ws in list(sockets):
        try:
            await ws.send_text(payload)
        except Exception:
            dead.add(ws)
    sockets -= dead


async def broadcast_picker_position(
    wave_id: int,
    operator_code: str,
    x: float,
    y: float,
    z_level: int,
) -> None:
    """
    Push a picker-position update to all subscribers of wave_id.

    Called by the simulation engine whenever a picker moves to a new location.
    """
    sockets = _subscribers.get(wave_id, set())
    if not sockets:
        return

    payload = json.dumps({
        "type":          "picker_position",
        "operator_code": operator_code,
        "x":             x,
        "y":             y,
        "z_level":       z_level,
    })
    dead: set[WebSocket] = set()
    for ws in list(sockets):
        try:
            await ws.send_text(payload)
        except Exception:
            dead.add(ws)
    sockets -= dead


async def broadcast_congestion_update(
    wave_id: int,
    aisle_label: str,
    congestion_index: float,
) -> None:
    """
    Push a congestion update to all subscribers of wave_id.

    Called by the simulation engine after each congestion-log write.
    """
    sockets = _subscribers.get(wave_id, set())
    if not sockets:
        return

    payload = json.dumps({
        "type":             "congestion_update",
        "aisle_label":      aisle_label,
        "congestion_index": congestion_index,
    })
    dead: set[WebSocket] = set()
    for ws in list(sockets):
        try:
            await ws.send_text(payload)
        except Exception:
            dead.add(ws)
    sockets -= dead


# ── Internal helpers ─────────────────────────────────────────────────────────

async def _build_status_snapshot(db, wave_id: int) -> dict:
    """
    Build the initial cell_update snapshot sent when a client first subscribes.

    Returns all 2,292 storage locations with their current occupancy status
    for the given wave (identified by wave_number, not PK).
    """
    result = await db.execute(
        text("""
            SELECT
                sl.original_location,
                CASE WHEN wa.id IS NOT NULL THEN 'occupied' ELSE 'empty' END AS status
            FROM storage_locations sl
            LEFT JOIN picking_waves pw ON pw.wave_number = :wn
            LEFT JOIN wave_assignments wa
                ON wa.location_id = sl.id
               AND wa.wave_id = pw.id
        """),
        {"wn": wave_id},
    )
    updates = [
        {"loc_id": row[0], "status": row[1]}
        for row in result.fetchall()
    ]
    return {"type": "cell_update", "wave_id": wave_id, "updates": updates}
