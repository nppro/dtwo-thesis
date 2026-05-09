"""
DTWO — 3D Geometry Seed Script
================================
Populates two static tables required by the Three.js warehouse scene:

  warehouse_zones  — 4 zone polygons that partition the warehouse floor
  rack_geometry    — back-to-back rack pair records derived from aisle_segments

Called from api/main.py lifespan() AFTER the existing nav_waypoints seed.
Both inserts are guarded by count checks so re-running is always idempotent.

Geometry reference (all units: centimetres)
-------------------------------------------
  Warehouse extent:  x ∈ [66, 686],  y ∈ [0, 1440]
  Left block:        x ∈ [86, 403],  y ∈ [0, 1440]   (aisles 13–26, zones A–R)
  Right block:       x ∈ [434, 666], y ∈ [540, 1440] (aisles 01–10, zones H–Q)
  Upper-right:       x ∈ [403, 686], y ∈ [0, 540]    → empty staging floor

Back-to-back rack pair architecture (32 cm structural frame, 58 cm corridors):
  y_front → rack front face
  y_back  → rack back face  (y_front + 32)
  depth_cm = 32 for paired racks, 16 for single-sided edge rows
"""
from __future__ import annotations

import logging
from collections import defaultdict
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

logger = logging.getLogger("dtwo.seed_3d_geometry")


# ── Zone seed data ─────────────────────────────────────────────────────────────

_ZONE_SEED = [
    dict(
        zone_key="left_upper",
        display_name="Left Upper Storage",
        x_min_cm=86.0,  x_max_cm=403.0,
        y_min_cm=0.0,   y_max_cm=540.0,
        display_color="#3b82f6",
    ),
    dict(
        zone_key="left_lower",
        display_name="Left Lower Storage",
        x_min_cm=86.0,  x_max_cm=403.0,
        y_min_cm=540.0, y_max_cm=1440.0,
        display_color="#8b5cf6",
    ),
    dict(
        zone_key="right_lower",
        display_name="Right Lower Storage",
        x_min_cm=434.0, x_max_cm=666.0,
        y_min_cm=540.0, y_max_cm=1440.0,
        display_color="#f59e0b",
    ),
    dict(
        zone_key="staging",
        display_name="Staging / Open Floor",
        x_min_cm=403.0, x_max_cm=686.0,
        y_min_cm=0.0,   y_max_cm=540.0,
        display_color="#10b981",
    ),
]


def _lookup_zone(x_center: float, y_center: float, zones: list) -> str | None:
    """Return zone_key for the given (x_center, y_center) point, or None."""
    for z in zones:
        if z.x_min_cm <= x_center <= z.x_max_cm and z.y_min_cm <= y_center <= z.y_max_cm:
            return z.zone_key
    return None


# ── Public entry point ─────────────────────────────────────────────────────────

def seed_3d_geometry(session: "Session") -> None:
    """
    Idempotent: inserts WarehouseZone and RackGeometry rows only if the tables
    are empty.  Safe to call on every API startup.
    """
    from db.models import AisleSegment, RackGeometry, WarehouseZone

    # ── Step 1: WarehouseZone (4 rows) ────────────────────────────────────────
    if session.query(WarehouseZone).count() == 0:
        zones = [WarehouseZone(**row) for row in _ZONE_SEED]
        session.add_all(zones)
        session.commit()
        logger.info(f"Seeded {len(zones)} warehouse_zones rows")
    else:
        logger.info("warehouse_zones already seeded — skipping")

    # ── Step 2: RackGeometry — derived from aisle_segments ───────────────────
    if session.query(RackGeometry).count() == 0:
        segments = (
            session.query(AisleSegment)
            .order_by(AisleSegment.y_start_cm, AisleSegment.x_start_cm)
            .all()
        )

        if not segments:
            logger.warning("No aisle_segments found — run scripts/ingest.py first")
            return

        # Group segments by their Y position (all aisle_segments are horizontal: y_start=y_end)
        by_y: dict[float, list] = defaultdict(list)
        for seg in segments:
            by_y[seg.y_start_cm].append(seg)

        unique_ys = sorted(by_y.keys())

        # Identify back-to-back pairs (gap ≤ 32 cm between consecutive Y rows)
        paired: set[float] = set()
        pairs: list[tuple[float, float]] = []

        for i in range(len(unique_ys) - 1):
            y1, y2 = unique_ys[i], unique_ys[i + 1]
            if y2 - y1 <= 32.0 and y1 not in paired and y2 not in paired:
                pairs.append((y1, y2))
                paired.add(y1)
                paired.add(y2)

        singles = [y for y in unique_ys if y not in paired]

        all_zones = session.query(WarehouseZone).all()
        racks: list[RackGeometry] = []

        # Paired back-to-back rack units
        for y_front, y_back in pairs:
            front_segs = by_y[y_front]
            back_segs  = by_y[y_back]

            for f_seg in front_segs:
                x_center = (f_seg.x_start_cm + f_seg.x_end_cm) / 2.0
                x_span   = abs(f_seg.x_end_cm - f_seg.x_start_cm)
                y_center = y_front + 16.0

                # Match back segment by X proximity (same rack group)
                b_seg = next(
                    (b for b in back_segs
                     if abs(b.x_start_cm - f_seg.x_start_cm) < 5.0),
                    None,
                )
                back_label = b_seg.label if b_seg else "none"

                racks.append(RackGeometry(
                    rack_id      = f"rack_{f_seg.label}_{back_label}_y{int(y_front)}",
                    front_label  = f_seg.label,
                    back_label   = back_label,
                    zone_key     = _lookup_zone(x_center, y_center, all_zones),
                    x_center_cm  = x_center,
                    y_front_cm   = y_front,
                    y_back_cm    = y_back,
                    y_center_cm  = y_center,
                    x_span_cm    = x_span,
                    depth_cm     = 32.0,
                    height_cm    = 400.0,
                    shelf_count  = 4,
                    block        = "left" if x_center <= 403.0 else "right",
                ))

        # Unpaired (single-sided) edge rows
        for y in singles:
            for seg in by_y[y]:
                x_center = (seg.x_start_cm + seg.x_end_cm) / 2.0
                x_span   = abs(seg.x_end_cm - seg.x_start_cm)

                racks.append(RackGeometry(
                    rack_id      = f"rack_{seg.label}_single_y{int(y)}",
                    front_label  = seg.label,
                    back_label   = "none",
                    zone_key     = _lookup_zone(x_center, y, all_zones),
                    x_center_cm  = x_center,
                    y_front_cm   = y,
                    y_back_cm    = y,
                    y_center_cm  = y,
                    x_span_cm    = x_span,
                    depth_cm     = 16.0,
                    height_cm    = 400.0,
                    shelf_count  = 4,
                    block        = "left" if x_center <= 403.0 else "right",
                ))

        session.add_all(racks)
        session.commit()
        logger.info(
            f"Seeded {len(racks)} rack_geometry rows "
            f"({len(pairs)} paired + {len(singles)} single) "
            f"from {len(segments)} aisle_segments"
        )
    else:
        logger.info("rack_geometry already seeded — skipping")
