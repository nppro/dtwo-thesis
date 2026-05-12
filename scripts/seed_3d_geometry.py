"""
DTWO — 3D Geometry Seed Script
================================
Populates two static tables required by the Three.js warehouse scene:

  warehouse_zones  — 4 zone polygons that partition the warehouse floor
  rack_geometry    — back-to-back rack pair records derived from aisle_segments

Run directly:
    python -m scripts.seed_3d_geometry

Both inserts are guarded by count checks so re-running is always idempotent.
To force a re-seed after truncating rack_geometry, run the script again.

Geometry reference (all units: centimetres)
-------------------------------------------
  Warehouse extent:  x ∈ [66, 686],  y ∈ [0, 1440]
  Left block:        x ∈ [86, 368],  y ∈ [0, 1440]   (aisles 13–26, zones A–R)
  Right block:       x ∈ [434, 666], y ∈ [540, 1440] (aisles 01–10, zones H–Q)
  Upper-right:       x ∈ [403, 686], y ∈ [0, 540]    → empty staging floor

Rack pair architecture (verified from Storage_Location.csv)
------------------------------------------------------------
  RACK DEPTH  = 32 cm  (front face y=0 to back face y=32 of same rack pair)
  PICKER AISLE = 58 cm (between back face of one pair and front face of next)

  Alternating gap pattern: 32, 58, 32, 58 … (32=rack, 58=aisle)

  Pair identification: gap ≤ 35 cm → back-to-back rack pair
  Waypoints sit at the midpoints of picker aisles (e.g. y=61 = (32+90)/2).

  Within each (y_front, block) group all column segments are merged into ONE
  wide rack record spanning the full block width:

    x_span   = x_end_of_last_column − x_start_of_first_column
    depth_cm = y_back − y_front           (≈ 32 cm for rack pairs)
    y_center = (y_front + y_back) / 2

  Single-sided edge rows (no 32-cm partner) get depth_cm = 16.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

from db.session import get_sync_session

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

# ── Constants ──────────────────────────────────────────────────────────────────

#: Maximum gap (cm) between adjacent y-rows that forms a back-to-back RACK PAIR.
#  Verified from Storage_Location.csv: rack depth = 32 cm, picker aisle = 58 cm.
#  We pair rows whose y-gap ≤ this threshold (i.e. the 32-cm rack-depth gaps).
_RACK_PAIR_MAX_GAP_CM = 35.0

#: x boundary (cm) separating the left block from the right block.
_BLOCK_X_THRESHOLD = 403.0


# ── Helpers ────────────────────────────────────────────────────────────────────

def _lookup_zone(x_center: float, y_center: float, zones: list) -> str | None:
    """Return zone_key for the given (x_center, y_center) point, or None."""
    for z in zones:
        if z.x_min_cm <= x_center <= z.x_max_cm and z.y_min_cm <= y_center <= z.y_max_cm:
            return z.zone_key
    return None


def _block_of_seg(seg) -> str:
    """Classify an AisleSegment as 'left' or 'right' based on its x midpoint."""
    x_mid = (seg.x_start_cm + seg.x_end_cm) / 2.0
    return "left" if x_mid <= _BLOCK_X_THRESHOLD else "right"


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

        # Group segments by their Y position (aisle_segments are horizontal: y_start=y_end)
        by_y: dict[float, list] = defaultdict(list)
        for seg in segments:
            by_y[seg.y_start_cm].append(seg)

        unique_ys = sorted(by_y.keys())

        # ── Find back-to-back rack pairs (gap ≤ 35 cm = rack depth ≈ 32 cm) ──
        #
        # Verified from Storage_Location.csv: alternating 32/58 cm gaps.
        #   32 cm = rack depth (front face y=0 → back face y=32 of same rack)
        #   58 cm = picker aisle (space between adjacent rack pairs)
        #
        # We pair consecutive y-rows whose gap ≤ _RACK_PAIR_MAX_GAP_CM.
        # This correctly identifies (y=0,y=32), (y=90,y=122), (y=180,y=212) …
        #
        paired: set[float] = set()
        pairs: list[tuple[float, float]] = []

        for i in range(len(unique_ys) - 1):
            y1, y2 = unique_ys[i], unique_ys[i + 1]
            gap = y2 - y1
            if gap <= _RACK_PAIR_MAX_GAP_CM:
                if y1 not in paired and y2 not in paired:
                    pairs.append((y1, y2))
                    paired.add(y1)
                    paired.add(y2)

        singles = [y for y in unique_ys if y not in paired]

        all_zones = session.query(WarehouseZone).all()
        racks: list[RackGeometry] = []

        # ── Paired back-to-back rack units ────────────────────────────────────
        #
        # Each (y_front, y_back) pair may span TWO blocks (left and right).
        # We create at most ONE wide rack per block, merging all column segments
        # for that block into a single RackGeometry row with:
        #
        #   x_span   = rightmost_x_end  − leftmost_x_start
        #   depth_cm = y_back − y_front  (the actual picker-aisle depth, ≈58 cm)
        #   y_center = (y_front + y_back) / 2
        #
        for y_front, y_back in pairs:
            front_segs = by_y[y_front]
            back_segs  = by_y[y_back]
            depth_cm   = y_back - y_front          # ≈ 58 cm
            y_center   = (y_front + y_back) / 2.0

            for block in ("left", "right"):
                f_block = [s for s in front_segs if _block_of_seg(s) == block]
                b_block = [s for s in back_segs  if _block_of_seg(s) == block]
                if not f_block:
                    continue  # this block has no racks at this y

                # Merge all column segments into one span
                x_start  = min(s.x_start_cm for s in f_block)
                x_end    = max(s.x_end_cm   for s in f_block)
                x_span   = x_end - x_start
                x_center = (x_start + x_end) / 2.0

                # Use the leftmost column's label as the representative label
                f_rep = min(f_block, key=lambda s: s.x_start_cm)
                b_rep = min(b_block, key=lambda s: s.x_start_cm) if b_block else None

                racks.append(RackGeometry(
                    rack_id      = f"rack_{f_rep.label}_{b_rep.label if b_rep else 'none'}_y{int(y_front)}_{block}",
                    front_label  = f_rep.label,
                    back_label   = b_rep.label if b_rep else "none",
                    zone_key     = _lookup_zone(x_center, y_center, all_zones),
                    x_center_cm  = x_center,
                    y_front_cm   = y_front,
                    y_back_cm    = y_back,
                    y_center_cm  = y_center,
                    x_span_cm    = x_span,
                    depth_cm     = depth_cm,
                    height_cm    = 400.0,
                    shelf_count  = 4,
                    block        = block,
                ))

        # ── Unpaired (single-sided) edge rows ─────────────────────────────────
        for y in singles:
            for block in ("left", "right"):
                segs = [s for s in by_y[y] if _block_of_seg(s) == block]
                if not segs:
                    continue

                x_start  = min(s.x_start_cm for s in segs)
                x_end    = max(s.x_end_cm   for s in segs)
                x_span   = x_end - x_start
                x_center = (x_start + x_end) / 2.0
                rep      = min(segs, key=lambda s: s.x_start_cm)

                racks.append(RackGeometry(
                    rack_id      = f"rack_{rep.label}_single_y{int(y)}_{block}",
                    front_label  = rep.label,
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
                    block        = block,
                ))

        session.add_all(racks)
        session.commit()
        logger.info(
            f"Seeded {len(racks)} rack_geometry rows "
            f"({len(pairs)} paired pairs × ≤2 blocks + {len(singles)} single faces) "
            f"from {len(segments)} aisle_segments"
        )
    else:
        logger.info("rack_geometry already seeded — skipping")


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    with get_sync_session() as session:
        seed_3d_geometry(session)


if __name__ == "__main__":
    main()
