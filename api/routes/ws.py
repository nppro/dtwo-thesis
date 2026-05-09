"""
DTWO API — WebSocket Routes (3D simulation phase)
===================================================
WS /ws/simulation/{run_uuid}

Streams simulation state to the frontend every 200 ms.  Four message types:

  state_update   — emitted every 200 ms: live picker positions from congestion_logs
  wave_complete  — emitted when a new wave number is detected in the logs
  run_complete   — emitted when simulation_runs.status transitions to completed/failed
  alert          — emitted when a segment's blocking_probability ≥ 0.7

Design constraints:
  - NEVER use asyncpg — only psycopg 3.3.2 [binary] (SyncSessionLocal)
  - DB reads run inside loop.run_in_executor() (SimPy + psycopg are synchronous)
  - asyncio.sleep(0.2) drives the main loop (200 ms poll interval)
  - WebSocket disconnects cleanly on client close or run completion
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from db.session import SyncSessionLocal

logger = logging.getLogger("dtwo.api.ws")

router = APIRouter()

# Alert threshold: segments above this blocking_probability emit an alert message
_ALERT_THRESHOLD = 0.7


# ── Synchronous DB helpers (called via run_in_executor) ───────────────────────

def _fetch_run_status(run_uuid: str) -> dict[str, Any] | None:
    """
    Return {id, status, condition_label} for a simulation_run, or None.
    Runs synchronously inside ThreadPoolExecutor.
    """
    with SyncSessionLocal() as session:
        from sqlalchemy import text
        result = session.execute(
            text(
                "SELECT id, status, condition_label FROM simulation_runs "
                "WHERE run_uuid = :uuid"
            ),
            {"uuid": run_uuid},
        )
        row = result.fetchone()
        if row is None:
            return None
        return {"id": int(row[0]), "status": str(row[1]), "condition_label": str(row[2]) if row[2] else ""}


def _fetch_latest_congestion(run_id: int) -> dict[str, Any]:
    """
    Return the latest congestion snapshot for all aisle segments.

    Queries congestion_logs WHERE occupancy > 0 at the max timestamp_sim.
    Returns:
      sim_time_s          — latest simulation clock value
      wave_number         — approximated from sim_time_s (placeholder)
      pickers_in_aisles   — list of {segment_label, occupancy, blocking_probability}
      active_aisle_count  — count of segments with occupancy > 0
      blocked_aisle_count — count of segments with was_blocked=True
    Runs synchronously inside ThreadPoolExecutor.
    """
    with SyncSessionLocal() as session:
        from sqlalchemy import text

        # Latest sim timestamp for this run
        max_t_result = session.execute(
            text(
                "SELECT MAX(timestamp_sim) FROM congestion_logs "
                "WHERE simulation_run_id = :run_id"
            ),
            {"run_id": run_id},
        )
        max_t = max_t_result.scalar()
        if max_t is None:
            return {
                "sim_time_s": 0.0,
                "wave_number": 0,
                "pickers_in_aisles": [],
                "active_aisle_count": 0,
                "blocked_aisle_count": 0,
            }

        # All aisle states at the latest timestamp
        seg_result = session.execute(
            text(
                """
                SELECT a.label,
                       cl.occupancy,
                       COALESCE(cl.blocking_probability, 0.0) AS bp,
                       cl.was_blocked
                FROM congestion_logs cl
                JOIN aisle_segments a ON cl.aisle_segment_id = a.id
                WHERE cl.simulation_run_id = :run_id
                  AND cl.timestamp_sim      = :max_t
                ORDER BY a.label
                """
            ),
            {"run_id": run_id, "max_t": max_t},
        )
        rows = seg_result.fetchall()

        pickers_in_aisles = []
        active_count  = 0
        blocked_count = 0
        for r in rows:
            if r[1] > 0:                  # occupancy > 0
                active_count += 1
                pickers_in_aisles.append({
                    "segment_label":      str(r[0]),
                    "occupancy":          int(r[1]),
                    "blocking_probability": float(r[2]),
                })
            if r[3]:                      # was_blocked
                blocked_count += 1

        # Approximate wave_number from sim_time (10 min fixed waves = 600 s)
        wave_number = max(1, int(float(max_t) // 600) + 1)

        return {
            "sim_time_s":         float(max_t),
            "wave_number":        wave_number,
            "pickers_in_aisles":  pickers_in_aisles,
            "active_aisle_count": active_count,
            "blocked_aisle_count": blocked_count,
        }


def _fetch_final_metrics(run_id: int) -> dict[str, Any]:
    """Return the 6 primary metrics for a completed run."""
    with SyncSessionLocal() as session:
        from sqlalchemy import text
        result = session.execute(
            text(
                "SELECT metric_name, value FROM simulation_metrics "
                "WHERE run_id = :run_id"
            ),
            {"run_id": run_id},
        )
        m = {str(r[0]): float(r[1]) for r in result.fetchall()}
        tpm = m.get("throughput_lines_per_min")
        return {
            "fulfillment_time_s":      m.get("fulfillment_time_s"),
            "travel_distance_cm":      m.get("total_travel_cm"),
            "congestion_index":        m.get("congestion_index"),
            "labor_utilization":       m.get("labor_utilization"),
            "throughput_lines_per_hour": (tpm * 60.0) if tpm else None,
            "wave_balance_score":      m.get("wave_balance_score"),
        }


# ── WebSocket endpoint ─────────────────────────────────────────────────────────

@router.websocket("/simulation/{run_uuid}")
async def ws_simulation(websocket: WebSocket, run_uuid: str) -> None:
    """
    Stream simulation state for a given run_uuid at 200 ms intervals.

    Message flow:
      1. Immediately attempt to resolve run_uuid → run_id.
         If not found, close with code 1008 (policy violation).
      2. Every 200 ms:
         a. Fetch run status (sync, via executor).
         b. If completed/failed → send run_complete → close.
         c. Fetch latest congestion snapshot → send state_update.
         d. Check for high-congestion alerts → send alert messages.
      3. On WebSocketDisconnect: exit cleanly.
    """
    await websocket.accept()
    loop = asyncio.get_event_loop()

    # ── Resolve run ───────────────────────────────────────────────────────────
    run_info = await loop.run_in_executor(None, _fetch_run_status, run_uuid)
    if run_info is None:
        await websocket.send_text(json.dumps({
            "type": "error",
            "message": f"run_uuid '{run_uuid}' not found",
        }))
        await websocket.close(code=1008)
        return

    run_id = run_info["id"]
    last_wave_number = 0
    logger.info(f"WS connected for run_uuid={run_uuid} run_id={run_id}")

    try:
        while True:
            await asyncio.sleep(0.2)   # 200 ms poll interval

            # ── Check run status ──────────────────────────────────────────────
            run_info = await loop.run_in_executor(None, _fetch_run_status, run_uuid)
            if run_info is None:
                break

            status = run_info["status"]

            # ── Fetch congestion snapshot ─────────────────────────────────────
            snapshot = await loop.run_in_executor(None, _fetch_latest_congestion, run_id)

            # ── state_update ──────────────────────────────────────────────────
            await websocket.send_text(json.dumps({
                "type":               "state_update",
                "sim_time_s":         snapshot["sim_time_s"],
                "wave_number":        snapshot["wave_number"],
                "pickers_in_aisles":  snapshot["pickers_in_aisles"],
                "active_aisle_count": snapshot["active_aisle_count"],
                "blocked_aisle_count": snapshot["blocked_aisle_count"],
            }))

            # ── wave_complete (new wave detected) ─────────────────────────────
            current_wave = snapshot["wave_number"]
            if current_wave > last_wave_number and last_wave_number > 0:
                await websocket.send_text(json.dumps({
                    "type":        "wave_complete",
                    "wave_number": last_wave_number,
                    "metrics":     {},   # placeholder — detailed metrics in run_complete
                }))
            last_wave_number = current_wave

            # ── alert messages for high-congestion segments ───────────────────
            for seg in snapshot["pickers_in_aisles"]:
                bp = seg["blocking_probability"]
                if bp >= _ALERT_THRESHOLD:
                    await websocket.send_text(json.dumps({
                        "type":     "alert",
                        "severity": "high",
                        "message":  f"High congestion in {seg['segment_label']}",
                        "aisle":    seg["segment_label"],
                        "value":    round(bp, 3),
                    }))

            # ── run_complete → close ──────────────────────────────────────────
            if status in ("completed", "failed"):
                final_metrics = await loop.run_in_executor(None, _fetch_final_metrics, run_id)
                total_sim_time = snapshot["sim_time_s"]
                await websocket.send_text(json.dumps({
                    "type":            "run_complete",
                    "final_metrics":   final_metrics,
                    "total_sim_time_s": total_sim_time,
                }))
                logger.info(f"WS run_uuid={run_uuid} completed — closing socket")
                await websocket.close()
                break

    except WebSocketDisconnect:
        logger.info(f"WS client disconnected for run_uuid={run_uuid}")
    except Exception as exc:
        logger.exception(f"WS error for run_uuid={run_uuid}: {exc}")
        try:
            await websocket.close(code=1011)
        except Exception:
            pass
