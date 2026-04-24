"""
DTWO — Populate aisle_segments from storage_locations
======================================================
Derives warehouse aisle topology from stored location coordinates.
Each unique aisle label (e.g. "A-14") becomes one AisleSegment row.
Idempotent: safe to re-run.

Usage:
    python -m scripts.populate_aisle_segments
"""
from __future__ import annotations

import logging
import sys

from sqlalchemy.dialects.postgresql import insert as pg_insert

from db.models import AisleSegment, StorageLocation
from db.session import get_sync_session

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("dtwo.aisle_segments")


def parse_aisle_label(original_location: str) -> str:
    """
    Extract the aisle segment label from a storage location code.
    "A-14-11" → "A-14"
    "H-06-13" → "H-06"
    """
    parts = original_location.rsplit("-", 1)
    return parts[0]  # everything before the last dash


def populate(session) -> int:
    locs = session.query(StorageLocation).all()
    if not locs:
        logger.error("storage_locations table is empty — run ingest first")
        sys.exit(1)

    # Group by aisle label
    aisle_data: dict[str, dict] = {}
    for loc in locs:
        label = parse_aisle_label(loc.original_location)
        if label not in aisle_data:
            aisle_data[label] = {
                "label":       label,
                "x_start_cm":  loc.x_cm,
                "y_start_cm":  loc.y_cm,
                "x_end_cm":    loc.x_cm,
                "y_end_cm":    loc.y_cm,
                "capacity":    1,
            }
        else:
            d = aisle_data[label]
            d["x_start_cm"] = min(d["x_start_cm"], loc.x_cm)
            d["y_start_cm"] = min(d["y_start_cm"], loc.y_cm)
            d["x_end_cm"]   = max(d["x_end_cm"],   loc.x_cm)
            d["y_end_cm"]   = max(d["y_end_cm"],   loc.y_cm)

    rows = list(aisle_data.values())
    logger.info(f"Derived {len(rows)} aisle segments")
    logger.info(f"Sample labels: {sorted(aisle_data)[:5]}")

    stmt = pg_insert(AisleSegment.__table__).values(rows)
    stmt = stmt.on_conflict_do_nothing(index_elements=["label"])
    session.execute(stmt)
    session.commit()
    logger.info("aisle_segments populated")
    return len(rows)


def main() -> None:
    with get_sync_session() as session:
        populate(session)


if __name__ == "__main__":
    main()
