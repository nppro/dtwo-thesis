"""
DTWO — Inventory Seed Script
==============================
Seeds the inventory_cells table from two CSV storage-assignment files:

  Class_Based_Storage.csv  → storage_type='class_based'
    Delimiter: semicolon (;), UTF-8 BOM present
    Columns: Location ; ABCCOD ; 1 ; 2 ; ... ; 18
    Each column 1–18 encodes "SKU_CODE;quantity" for one simulation scenario.

  Random_Storage.csv       → storage_type='random'
    Delimiter: comma (,), no BOM
    Columns: originalLocation , col_1 , col_2 , ... , col_18
    Each col_N encodes "SKU;quantity" for one simulation scenario.

The 18 columns are 18 different simulation scenarios — NOT 18 physical bin
positions.  Each row + scenario combination becomes one InventoryCell row.
Total rows: ~41,256 (class_based) + ~41,274 (random) = ~82,530.

Run:
    python -m scripts.seed_inventory [--data-dir PATH] [--batch-size N]

Idempotent: deletes all existing inventory_cells rows before re-inserting.
Driver: psycopg 3.3.2 [binary] — no asyncpg used anywhere in this script.
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import pandas as pd

from sqlalchemy import text

from db.session import get_sync_session
from db.models import InventoryCell, StorageLocation

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
)
logger = logging.getLogger("dtwo.seed_inventory")


# ── rack-face resolution ───────────────────────────────────────────────────────

def _build_segment_rack_dict(
    session,
) -> dict[str, tuple[str, bool]]:
    """
    Build an aisle_segment.label → (rack_id, is_front) lookup dict by joining
    aisle_segments with rack_geometry spatially.

    Why not use RackGeometry.front_label / back_label directly?
    seed_3d_geometry.py stores only the *leftmost* column segment's label in
    front_label (via ``f_rep = min(f_block, key=lambda s: s.x_start_cm)``).
    A rack group spanning aisles A-13 through A-18 would have front_label="A-13",
    so looking up "A-14" (from "A-14-11") would silently return None.

    The correct approach mirrors the layout API (warehouse.py C7/C8):
    join aisle_segments to rack_geometry using:
      - y-row match: abs(seg.y_start_cm - rg.y_front_cm) < 1.0
                  OR abs(seg.y_start_cm - rg.y_back_cm)  < 1.0
      - x-range overlap: seg.x_start_cm falls within rg's x span

    is_front is True when the segment's y-row matches y_front_cm,
    False when it matches y_back_cm.

    nav_waypoints and storage_locations are intentionally excluded here:
    we build the label→rack mapping once from geometry tables, then resolve
    each cell_id's aisle label at seed time via resolve_rack().
    """
    rows = session.execute(text("""
        SELECT
            a.label,
            rg.rack_id,
            CASE
                WHEN abs(a.y_start_cm - rg.y_front_cm) <= abs(a.y_start_cm - rg.y_back_cm)
                THEN true
                ELSE false
            END AS is_front
        FROM aisle_segments a
        JOIN rack_geometry rg ON (
            (   abs(a.y_start_cm - rg.y_front_cm) < 1.0
             OR abs(a.y_start_cm - rg.y_back_cm)  < 1.0
            )
            AND a.x_start_cm BETWEEN rg.x_center_cm - rg.x_span_cm / 2.0 - 2.0
                                 AND rg.x_center_cm + rg.x_span_cm / 2.0 + 2.0
        )
    """)).fetchall()

    seg_rack: dict[str, tuple[str, bool]] = {}
    for label, rack_id, is_front in rows:
        seg_rack[label] = (rack_id, bool(is_front))

    logger.info(
        "Segment→rack dict built: %d / %d aisle segments resolved",
        len(seg_rack),
        session.execute(text("SELECT COUNT(*) FROM aisle_segments")).scalar(),
    )
    return seg_rack


def resolve_rack(
    cell_id: str,
    seg_rack: dict[str, tuple[str, bool]],
) -> tuple[str | None, bool]:
    """
    Derive the aisle-segment label from a cell_id and look it up in seg_rack.

    Uses rsplit("-", 1) to strip the shelf suffix, consistent with
    populate_aisle_segments.py::parse_aisle_label():
        "A-14-11" → aisle_label "A-14"
        "H-06-13" → aisle_label "H-06"

    The old approach used split("-")[:2] which also gives "A-14", but rsplit
    is more robust for any label format (handles extra dashes in zone prefix).

    Returns (rack_id, is_front). Falls back to (None, True) if the aisle is
    not in the dict (e.g. edge rows outside the paired rack geometry).
    """
    aisle_label = cell_id.rsplit("-", 1)[0]   # "A-14-11" → "A-14"
    if aisle_label in seg_rack:
        return seg_rack[aisle_label]
    logger.debug("No rack found for aisle label %r (cell_id=%r)", aisle_label, cell_id)
    return None, True


# ── CSV parsing helpers ────────────────────────────────────────────────────────

def _parse_cell(raw: str) -> tuple[str, float] | None:
    """
    Parse a scenario cell value like '"8551FLX;15.0"' or 'SomeRef;8.0'.
    Returns (sku, quantity) or None if the cell is empty / malformed.
    """
    if not raw or not isinstance(raw, str):
        return None
    cleaned = raw.strip().strip('"')
    if not cleaned or cleaned.lower() == "nan":
        return None
    parts = cleaned.split(";")
    if len(parts) != 2:
        return None
    sku_raw, qty_raw = parts
    sku = sku_raw.strip()
    try:
        quantity = float(qty_raw.strip())
    except ValueError:
        return None
    if not sku:
        return None
    return sku, quantity


# ── main seeding functions ─────────────────────────────────────────────────────

def _seed_class_based(
    data_dir: Path,
    session,
    location_dict: dict[str, int],
    seg_rack: dict[str, tuple[str, bool]],
    batch_size: int,
) -> int:
    """Parse Class_Based_Storage.csv and insert InventoryCell rows."""
    csv_path = data_dir / "Class_Based_Storage.csv"
    logger.info("Reading %s", csv_path)

    # BOM-aware read; semicolon-delimited
    df = pd.read_csv(
        csv_path,
        sep=";",
        encoding="utf-8-sig",   # strips UTF-8 BOM if present
        dtype=str,
    )
    df.columns = [c.strip() for c in df.columns]

    # Expected columns: Location, ABCCOD, 1 … 18
    scenario_cols = [str(i) for i in range(1, 19)]   # "1" through "18"

    missing = {"Location", "ABCCOD"} - set(df.columns)
    if missing:
        raise ValueError(f"Class_Based_Storage.csv missing columns: {missing}")
    missing_sc = set(scenario_cols) - set(df.columns)
    if missing_sc:
        raise ValueError(
            f"Class_Based_Storage.csv missing scenario columns: {missing_sc}"
        )

    batch: list[InventoryCell] = []
    inserted = 0
    skipped_loc = 0
    skipped_empty = 0

    for _, row in df.iterrows():
        cell_id   = str(row["Location"]).strip()
        abc_raw   = str(row["ABCCOD"]).strip()
        abc_class = None if abc_raw.lower() in ("nan", "") else abc_raw

        location_id = location_dict.get(cell_id)
        if location_id is None:
            skipped_loc += 1
            continue

        # z_level: FIRST digit of the third dash-segment encodes the shelf level.
        # Slot code format: tens digit = z_level, ones digit = sub-column within aisle.
        #   "A-14-11" → slot_code "11" → tens=1 → z_level=1  (sub-col 1)
        #   "A-14-12" → slot_code "12" → tens=1 → z_level=1  (sub-col 2)
        #   "A-14-21" → slot_code "21" → tens=2 → z_level=2  (sub-col 1)
        #   "A-14-30" → slot_code "30" → tens=3 → z_level=3  (single sub-col)
        # Using [-1] (last digit) was WRONG: it returned 2 for "12" (z=1) etc.
        try:
            z_level = int(str(cell_id).split("-")[2][0])
        except (IndexError, ValueError):
            z_level = 1

        rack_id, is_front = resolve_rack(cell_id, seg_rack)

        for scenario_index, col_name in enumerate(scenario_cols):
            parsed = _parse_cell(str(row.get(col_name, "")))
            if parsed is None:
                skipped_empty += 1
                continue
            sku, quantity = parsed
            batch.append(
                InventoryCell(
                    location_id=location_id,
                    rack_id=rack_id,
                    sku=sku,
                    quantity=quantity,
                    z_level=z_level,
                    is_front=is_front,
                    scenario_index=scenario_index,
                    storage_type="class_based",
                    abc_class=abc_class,
                    status="stored",
                )
            )
            if len(batch) >= batch_size:
                session.add_all(batch)
                session.flush()
                inserted += len(batch)
                batch = []
                logger.debug("  class_based: flushed %d rows so far", inserted)

    if batch:
        session.add_all(batch)
        session.flush()
        inserted += len(batch)

    logger.info(
        "class_based: %d rows inserted, %d locations skipped, %d empty cells skipped",
        inserted, skipped_loc, skipped_empty,
    )
    return inserted


def _seed_random(
    data_dir: Path,
    session,
    location_dict: dict[str, int],
    seg_rack: dict[str, tuple[str, bool]],
    batch_size: int,
) -> int:
    """Parse Random_Storage.csv and insert InventoryCell rows."""
    csv_path = data_dir / "Random_Storage.csv"
    logger.info("Reading %s", csv_path)

    # No BOM; comma-delimited
    df = pd.read_csv(
        csv_path,
        sep=",",
        encoding="utf-8",
        dtype=str,
    )
    df.columns = [c.strip() for c in df.columns]

    # Expected columns: originalLocation, col_1 … col_18
    scenario_cols = [f"col_{i}" for i in range(1, 19)]

    if "originalLocation" not in df.columns:
        raise ValueError("Random_Storage.csv missing column: originalLocation")
    missing_sc = set(scenario_cols) - set(df.columns)
    if missing_sc:
        raise ValueError(
            f"Random_Storage.csv missing scenario columns: {missing_sc}"
        )

    batch: list[InventoryCell] = []
    inserted = 0
    skipped_loc = 0
    skipped_empty = 0

    for _, row in df.iterrows():
        cell_id = str(row["originalLocation"]).strip()

        location_id = location_dict.get(cell_id)
        if location_id is None:
            skipped_loc += 1
            continue

        # z_level: FIRST digit of slot_code (tens digit = shelf level). See class_based
        # section above for full explanation of the "XY" slot_code encoding.
        try:
            z_level = int(str(cell_id).split("-")[2][0])
        except (IndexError, ValueError):
            z_level = 1

        rack_id, is_front = resolve_rack(cell_id, seg_rack)

        for scenario_index, col_name in enumerate(scenario_cols):
            parsed = _parse_cell(str(row.get(col_name, "")))
            if parsed is None:
                skipped_empty += 1
                continue
            sku, quantity = parsed
            batch.append(
                InventoryCell(
                    location_id=location_id,
                    rack_id=rack_id,
                    sku=sku,
                    quantity=quantity,
                    z_level=z_level,
                    is_front=is_front,
                    scenario_index=scenario_index,
                    storage_type="random",
                    abc_class=None,
                    status="stored",
                )
            )
            if len(batch) >= batch_size:
                session.add_all(batch)
                session.flush()
                inserted += len(batch)
                batch = []
                logger.debug("  random: flushed %d rows so far", inserted)

    if batch:
        session.add_all(batch)
        session.flush()
        inserted += len(batch)

    logger.info(
        "random: %d rows inserted, %d locations skipped, %d empty cells skipped",
        inserted, skipped_loc, skipped_empty,
    )
    return inserted


# ── entry point ────────────────────────────────────────────────────────────────

def seed(data_dir: Path, batch_size: int = 500) -> None:
    """
    Seed inventory_cells from both CSV files.  Idempotent: clears the table
    before each run so re-seeding is always safe.
    """
    logger.info("=== seed_inventory starting ===")
    logger.info("  data_dir   : %s", data_dir)
    logger.info("  batch_size : %d", batch_size)

    with get_sync_session() as session:
        try:
            # ── Step 1: build location_id lookup ──────────────────────────────────
            logger.info("Building location_id lookup from DB …")
            loc_rows = session.query(
                StorageLocation.id,
                StorageLocation.original_location,
            ).all()
            location_dict: dict[str, int] = {
                orig: loc_id for loc_id, orig in loc_rows
            }
            logger.info("  %d locations loaded", len(location_dict))

            # ── Step 2: build aisle_segment → rack_id lookup via spatial join ──────
            # Joins aisle_segments to rack_geometry by y-row + x-range overlap.
            # This resolves ALL column labels (not just the leftmost representative
            # label stored in RackGeometry.front_label / back_label), which was the
            # root cause of rack_id = NULL for cells like "A-14-11".
            seg_rack = _build_segment_rack_dict(session)

            # ── Step 3: idempotent reset ───────────────────────────────────────────
            deleted = session.query(InventoryCell).delete()
            session.flush()
            logger.info("Cleared %d existing inventory_cells rows", deleted)

            # ── Step 4: seed class_based ───────────────────────────────────────────
            n_class = _seed_class_based(
                data_dir, session, location_dict, seg_rack, batch_size
            )

            # ── Step 5: seed random ────────────────────────────────────────────────
            n_random = _seed_random(
                data_dir, session, location_dict, seg_rack, batch_size
            )

            session.commit()

        except Exception:
            session.rollback()
            raise

    total = n_class + n_random
    logger.info(
        "=== seed_inventory complete: %d total rows "
        "(%d class_based + %d random) ===",
        total, n_class, n_random,
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="DTWO Inventory Seed Script — populates inventory_cells table"
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("../datasets/footwear_warehouse"),
        help="Path to folder containing Class_Based_Storage.csv, "
             "Random_Storage.csv, Storage_Location.csv "
             "(Docker default: /app/data/footwear_warehouse)",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=500,
        help="Rows per bulk insert batch (default: 500)",
    )
    args = parser.parse_args()

    if not args.data_dir.exists():
        logger.error("data-dir does not exist: %s", args.data_dir)
        sys.exit(1)

    seed(args.data_dir, args.batch_size)


if __name__ == "__main__":
    main()
