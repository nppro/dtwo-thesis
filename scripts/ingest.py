"""
DTWO Data Ingestion Pipeline
==============================
Reads all 4 footwear warehouse CSVs and loads into PostgreSQL.
Idempotent: safe to re-run (INSERT ... ON CONFLICT DO NOTHING).
Run order respects FK dependencies across all 12 tables.

Usage:
    python -m scripts.ingest [--data-dir PATH] [--batch-size N] [--dry-run]

Arguments:
    --data-dir    Path to folder containing the 4 CSVs
                  (default: ../../datasets/footwear_warehouse — adjust for
                   Docker: /app/data/footwear_warehouse)
    --batch-size  Rows per bulk insert batch (default: 500)
    --dry-run     Parse and validate CSVs without writing to DB.
                  Does NOT open a database connection.
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import pandas as pd
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from db.models import (
    CustomerOrder, NavigationWaypoint, Operator, OrderLine,
    PickingWave, Product, ShelfCell, StorageLocation, WaveAssignment,
)
from db.session import get_sync_session
from scripts.load_csv import safe_read_csv

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("dtwo.ingest")

# Operators active in Picking_Wave; absent ones → is_active=False
_WAVE_OPERATORS_ABSENT = {"Operator_12", "Operator_13"}


# ── PASS 1A: Operators ────────────────────────────────────

def ingest_operators(
    df_orders: pd.DataFrame,
    df_waves: pd.DataFrame,
    session: Session,
    batch_size: int,
) -> dict[str, int]:
    """
    Extract unique operator codes from Customer_Order and Picking_Wave.
    Sets is_active=False for Operator_12 and Operator_13 (appear in
    orders only, not in any wave pick event — confirmed from CSV).
    Returns dict: {operator_code: operator_id}
    """
    codes: set[str] = set()
    for col_src, df in [("operator", df_orders), ("operator", df_waves)]:
        if col_src in df.columns:
            codes.update(df[col_src].dropna().str.strip().unique().tolist())
    codes.discard("")
    logger.info(f"Operators found: {len(codes)}")

    rows = [
        {"code": code, "is_active": code not in _WAVE_OPERATORS_ABSENT}
        for code in sorted(codes)
    ]
    _bulk_upsert(session, Operator, rows,
                 conflict_cols=["code"], batch_size=batch_size)
    session.flush()
    return {op.code: op.id for op in session.query(Operator).all()}


# ── PASS 1B: Products ─────────────────────────────────────

def ingest_products(
    path: Path,
    session: Session,
    batch_size: int,
) -> dict[str, int]:
    """
    Load Product.csv → products table.
    CSV columns: Reference; ABCCOD; Sector
    Returns dict: {reference: product_id}
    """
    df = safe_read_csv(path / "Product.csv")
    df = df.rename(columns={
        "Reference": "reference",
        "ABCCOD":    "abc_class",
        "Sector":    "sector",
    })
    required = {"reference", "abc_class", "sector"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Product.csv missing columns: {missing}")

    df = df[df["reference"].str.len() > 0].drop_duplicates("reference")
    logger.info(f"Products to ingest: {len(df):,}")

    rows = df[["reference", "abc_class", "sector"]].to_dict("records")
    _bulk_upsert(session, Product, rows,
                 conflict_cols=["reference"], batch_size=batch_size)
    session.flush()
    return {p.reference: p.id for p in session.query(Product).all()}


# ── PASS 1C: Storage Locations ────────────────────────────

def ingest_storage_locations(
    path: Path,
    session: Session,
    batch_size: int,
) -> dict[str, int]:
    """
    Load Storage_Location.csv → storage_locations table.
    CSV columns: originalLocation, position, x, y, z
    Coordinates in centimetres.
    Confirmed ranges: x ∈ [86, 666] cm, y ∈ [0, 1440] cm, z ∈ {1,2,3,4}
    Returns dict: {original_location: location_id}
    """
    df = safe_read_csv(path / "Storage_Location.csv")
    df = df.rename(columns={
        "originalLocation": "original_location",
        "position":         "position_label",
        "x":                "x_cm",
        "y":                "y_cm",
        "z":                "z_cm",
    })
    required = {"original_location", "x_cm", "y_cm", "z_cm"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Storage_Location.csv missing columns: {missing}")

    df["x_cm"] = pd.to_numeric(df["x_cm"], errors="coerce")
    df["y_cm"] = pd.to_numeric(df["y_cm"], errors="coerce")
    df["z_cm"] = pd.to_numeric(df["z_cm"], errors="coerce")

    # z must be one of {1, 2, 3, 4} — four shelf levels
    valid_z = {1.0, 2.0, 3.0, 4.0}
    invalid_z = df[~df["z_cm"].isin(valid_z)]
    if not invalid_z.empty:
        logger.warning(
            f"Unexpected z values: {invalid_z['z_cm'].unique()} "
            f"({len(invalid_z)} rows)"
        )

    df = df.dropna(subset=["x_cm", "y_cm", "z_cm"])
    df = df.drop_duplicates("original_location")
    logger.info(
        f"Storage locations to ingest: {len(df):,}\n"
        f"  x_cm: [{df['x_cm'].min():.0f}, {df['x_cm'].max():.0f}] "
        f"  y_cm: [{df['y_cm'].min():.0f}, {df['y_cm'].max():.0f}] "
        f"  z_cm: {sorted(df['z_cm'].unique().tolist())}"
    )

    rows = df[["original_location", "position_label",
               "x_cm", "y_cm", "z_cm"]].to_dict("records")
    _bulk_upsert(session, StorageLocation, rows,
                 conflict_cols=["original_location"],
                 batch_size=batch_size)
    session.flush()
    return {loc.original_location: loc.id
            for loc in session.query(StorageLocation).all()}


# ── PASS 2A: Customer Orders ──────────────────────────────

def ingest_customer_orders(
    path: Path,
    operator_map: dict[str, int],
    session: Session,
    batch_size: int,
) -> dict[int, int]:
    """
    Load Customer_Order.csv → customer_orders table.
    Deduplicates on order_number (keeps first occurrence per order).
    Returns dict: {order_number(int): customer_order_id}
    """
    df = safe_read_csv(path / "Customer_Order.csv")
    df = df.rename(columns={
        "codCustomer":    "cod_customer",
        "orderNumber":    "order_number",
        "orderToCollect": "order_to_collect",
        "creationDate":   "created_at",
        "waveNumber":     "wave_number",
        "operator":       "operator_code",
    })
    df["order_number"]     = pd.to_numeric(df["order_number"], errors="coerce")
    df["order_to_collect"] = pd.to_numeric(df["order_to_collect"], errors="coerce")
    df["wave_number"]      = pd.to_numeric(df["wave_number"], errors="coerce")
    df["created_at"]       = pd.to_datetime(
        df["created_at"], dayfirst=True, errors="coerce"
    )

    # Ensure timezone-aware; fill NaT with epoch
    df["created_at"] = df["created_at"].fillna(
        pd.Timestamp("2000-01-01", tz="UTC")
    )
    if df["created_at"].dt.tz is None:
        df["created_at"] = df["created_at"].dt.tz_localize("UTC")
    else:
        df["created_at"] = df["created_at"].dt.tz_convert("UTC")

    df["operator_id"] = df["operator_code"].map(operator_map)
    df = df.dropna(subset=["order_number"]).drop_duplicates("order_number")
    logger.info(f"Customer orders to ingest: {len(df):,}")

    rows = [
        {
            "cod_customer":     str(r["cod_customer"]),
            "order_number":     int(r["order_number"]),
            "order_to_collect": (None if pd.isna(r["order_to_collect"])
                                 else int(r["order_to_collect"])),
            "created_at":       r["created_at"].to_pydatetime(),
            "wave_number":      (None if pd.isna(r["wave_number"])
                                 else int(r["wave_number"])),
            "operator_id":      (None if pd.isna(r.get("operator_id", float("nan")))
                                 else int(r["operator_id"])),
        }
        for _, r in df.iterrows()
    ]
    _bulk_upsert(session, CustomerOrder, rows,
                 conflict_cols=["order_number"], batch_size=batch_size)
    session.flush()
    return {o.order_number: o.id for o in session.query(CustomerOrder).all()}


# ── PASS 2B: Picking Waves ────────────────────────────────

def ingest_picking_waves(
    path: Path,
    operator_map: dict[str, int],
    session: Session,
    batch_size: int,
) -> dict[int, int]:
    """
    Load Picking_Wave.csv → picking_waves table.
    Deduplicates on wave_number (each wave has exactly one operator).
    Returns dict: {wave_number(int): picking_wave_id}
    """
    df = safe_read_csv(path / "Picking_Wave.csv")
    df = df.rename(columns={
        "waveNumber": "wave_number",
        "operator":   "operator_code",
    })
    df["wave_number"] = pd.to_numeric(df["wave_number"], errors="coerce")
    df["operator_id"] = df["operator_code"].map(operator_map)
    df = (df.dropna(subset=["wave_number"])
            .drop_duplicates("wave_number"))
    logger.info(f"Picking waves to ingest: {len(df):,}")

    rows = [
        {
            "wave_number": int(r["wave_number"]),
            "operator_id": (None if pd.isna(r.get("operator_id", float("nan")))
                            else int(r["operator_id"])),
        }
        for _, r in df.iterrows()
    ]
    _bulk_upsert(session, PickingWave, rows,
                 conflict_cols=["wave_number"], batch_size=batch_size)
    session.flush()
    return {w.wave_number: w.id for w in session.query(PickingWave).all()}


# ── PASS 3: Order Lines ───────────────────────────────────

def ingest_order_lines(
    path: Path,
    order_map: dict[int, int],
    product_map: dict[str, int],
    session: Session,
    batch_size: int,
) -> dict[tuple[int, int, float | None], int]:
    """
    Derive OrderLine rows from Customer_Order.csv.
    One CSV row = one line item (one product × size × quantity).

    Key includes size_us to handle orders with the same product
    in different sizes: {(order_id, product_id, size_us): order_line_id}

    Idempotency: checks existing row count first — skips if already loaded.
    """
    # Check if already loaded
    existing = session.query(OrderLine).count()
    if existing > 0:
        logger.info(
            f"order_lines already has {existing:,} rows — skipping re-insert. "
            f"Rebuilding map from DB."
        )
        return {
            (ol.order_id, ol.product_id, ol.size_us): ol.id
            for ol in session.query(OrderLine).all()
        }

    df = safe_read_csv(path / "Customer_Order.csv")
    df = df.rename(columns={
        "orderNumber":      "order_number",
        "Reference":        "reference",
        "Size (US)":        "size_us",
        "quantity (units)": "quantity",
    })
    df["order_number"] = pd.to_numeric(df["order_number"], errors="coerce")
    df["quantity"]     = pd.to_numeric(df["quantity"],     errors="coerce")
    df["size_us"]      = pd.to_numeric(df["size_us"],      errors="coerce")
    df = df.dropna(subset=["order_number", "reference", "quantity"])
    logger.info(f"Order lines to ingest: {len(df):,}")

    rows = []
    skipped = 0
    for _, r in df.iterrows():
        order_id   = order_map.get(int(r["order_number"]))
        product_id = product_map.get(str(r["reference"]).strip())
        if order_id is None or product_id is None:
            skipped += 1
            continue
        rows.append({
            "order_id":   order_id,
            "product_id": product_id,
            "size_us":    (None if pd.isna(r["size_us"])
                           else float(r["size_us"])),
            "quantity":   int(r["quantity"]),
        })

    if skipped:
        logger.warning(
            f"Skipped {skipped:,} order lines (unresolved order or product FK)"
        )

    # No natural unique key — plain INSERT (first run only, guarded above)
    _bulk_upsert(session, OrderLine, rows,
                 conflict_cols=None, batch_size=batch_size)
    session.flush()
    return {
        (ol.order_id, ol.product_id, ol.size_us): ol.id
        for ol in session.query(OrderLine).all()
    }


# ── PASS 4: Wave Assignments ──────────────────────────────

def ingest_wave_assignments(
    path: Path,
    wave_map: dict[int, int],
    order_line_map: dict[tuple[int, int, float | None], int],
    location_map: dict[str, int],
    order_map: dict[int, int],
    product_map: dict[str, int],
    session: Session,
    batch_size: int,
) -> None:
    """
    Build WaveAssignment rows by joining Picking_Wave.csv rows to:
      - wave_map           via waveNumber
      - order_map          via waveNumber + Reference from Customer_Order
      - order_line_map     via (order_id, product_id, size_us)
      - location_map       via locations field

    UniqueConstraint on (wave_id, order_line_id) — ON CONFLICT DO NOTHING.
    """
    df_wave   = safe_read_csv(path / "Picking_Wave.csv")
    df_orders = safe_read_csv(path / "Customer_Order.csv")

    df_wave = df_wave.rename(columns={
        "waveNumber":             "wave_number",
        "reference":              "reference",
        "Size (US)":              "size_us",
        "quantityToPick (units)": "quantity_to_pick",
        "locations":              "location_code",
    })
    df_orders = df_orders.rename(columns={
        "orderNumber": "order_number",
        "Reference":   "reference",
        "Size (US)":   "size_us",
        "waveNumber":  "wave_number",
    })

    for df in [df_wave, df_orders]:
        df["wave_number"] = pd.to_numeric(df["wave_number"], errors="coerce")

    df_wave["quantity_to_pick"] = pd.to_numeric(
        df_wave["quantity_to_pick"], errors="coerce"
    )
    df_wave["size_us"]   = pd.to_numeric(df_wave["size_us"],   errors="coerce")
    df_orders["size_us"] = pd.to_numeric(df_orders["size_us"], errors="coerce")
    df_orders["order_number"] = pd.to_numeric(
        df_orders["order_number"], errors="coerce"
    )

    # Join wave picks → orders on (wave_number, reference, size_us)
    merged = df_wave.merge(
        df_orders[["order_number", "reference", "size_us", "wave_number"]],
        on=["wave_number", "reference", "size_us"],
        how="left",
    )
    logger.info(f"Wave assignment candidates: {len(merged):,}")

    rows = []
    skipped = 0
    for _, r in merged.iterrows():
        wn = r["wave_number"]
        wave_id = wave_map.get(int(wn) if not pd.isna(wn) else -1)

        on = r.get("order_number")
        order_id = order_map.get(int(on) if not pd.isna(on) else -1)

        product_id = product_map.get(str(r.get("reference", "")).strip())
        size_us    = (None if pd.isna(r.get("size_us", float("nan")))
                      else float(r["size_us"]))
        ol_id = (order_line_map.get((order_id, product_id, size_us))
                 if (order_id and product_id) else None)

        loc_code = str(r.get("location_code", "")).strip()
        loc_id   = location_map.get(loc_code)

        qty = int(r["quantity_to_pick"]) if not pd.isna(
            r["quantity_to_pick"]) else 1

        if wave_id is None or ol_id is None:
            skipped += 1
            continue

        rows.append({
            "wave_id":          wave_id,
            "order_line_id":    ol_id,
            "location_id":      loc_id,
            "quantity_to_pick": qty,
        })

    if skipped:
        logger.warning(
            f"Skipped {skipped:,} wave assignments "
            f"(unresolved wave or order_line FK)"
        )

    # UniqueConstraint on (wave_id, order_line_id) — idempotent
    _bulk_upsert(session, WaveAssignment, rows,
                 conflict_cols=["wave_id", "order_line_id"],
                 batch_size=batch_size)
    session.flush()
    logger.info(f"Wave assignments inserted: {len(rows):,}")


# ── Bulk upsert helper ────────────────────────────────────

def _bulk_upsert(
    session: Session,
    model,
    rows: list[dict],
    conflict_cols: list[str] | None,
    batch_size: int,
) -> None:
    """
    INSERT rows in batches.
    If conflict_cols provided: INSERT ... ON CONFLICT DO NOTHING.
    If None: plain INSERT (caller must ensure no duplicates).
    """
    if not rows:
        logger.info(f"{model.__tablename__}: no rows to insert")
        return

    table = model.__table__
    total = len(rows)
    for start in range(0, total, batch_size):
        batch = rows[start: start + batch_size]
        stmt = pg_insert(table).values(batch)
        if conflict_cols:
            stmt = stmt.on_conflict_do_nothing(
                index_elements=conflict_cols
            )
        session.execute(stmt)

    logger.info(
        f"{model.__tablename__}: {total:,} rows processed "
        f"in {((total - 1) // batch_size) + 1} batches"
    )


# ── PASS 5: Navigation Waypoints ─────────────────────────

def ingest_nav_waypoints(
    nav_csv_path: Path,
    session: Session,
    batch_size: int,
) -> int:
    """
    Parse Support_Points_Navigation.csv and upsert into nav_waypoints.

    Uses load_nav_waypoints() from simulation.warehouse_graph (already public).
    After this runs once, the CSV is never needed again at runtime.

    Returns number of rows processed.
    """
    from simulation.warehouse_graph import load_nav_waypoints

    waypoints = load_nav_waypoints(nav_csv_path)   # {label: (x, y)}
    rows = []
    for label, (x, y) in waypoints.items():
        corridor = label.split("-")[0]             # "LC", "CC", "RC"
        rows.append({"label": label, "x_cm": x, "y_cm": y, "corridor": corridor})

    _bulk_upsert(
        session, NavigationWaypoint, rows,
        conflict_cols=["label"], batch_size=batch_size
    )
    session.flush()
    logger.info(f"Nav waypoints ingested: {len(rows)}")
    return len(rows)


# ── PASS 6: Shelf Cells from SVG ─────────────────────────

def _parse_svg_shelf_cells(svg_path: Path) -> list[dict]:
    """
    Parse one Layout_Z{n}.0.svg file and return a list of shelf cell dicts.
    Each dict: {z_level, x1_cm, y1_cm, x2_cm, y2_cm}

    Algorithm (verified on all 4 SVG files):
    - Matplotlib plot area: SVG x=[270,1944], y=[172.8,1281.6]
    - Warehouse cm:         x=[86,666],       y=[0,1440]
    - Y axis is FLIPPED (Matplotlib convention)
    - Shelf cells are rectangular <path> elements with clip-path attribute
    """
    import re

    # Extract z_level from filename (e.g. "Layout_Z3.0.svg" → 3)
    stem = svg_path.stem                       # "Layout_Z3.0"
    z_level = int(float(stem.split("_Z")[-1]))  # 3

    SVG_X_MIN, SVG_X_MAX = 270.0, 1944.0
    SVG_Y_MIN, SVG_Y_MAX = 172.8, 1281.6      # top, bottom (Y flipped)
    WH_X_MIN,  WH_X_MAX  = 86.0, 666.0
    WH_Y_MIN,  WH_Y_MAX  = 0.0, 1440.0

    def svg_to_wh(sx: float, sy: float) -> tuple[float, float]:
        wx = WH_X_MIN + (sx - SVG_X_MIN) / (SVG_X_MAX - SVG_X_MIN) * (WH_X_MAX - WH_X_MIN)
        wy = WH_Y_MIN + (SVG_Y_MAX - sy) / (SVG_Y_MAX - SVG_Y_MIN) * (WH_Y_MAX - WH_Y_MIN)
        return round(wx, 1), round(wy, 1)

    RECT_RE = re.compile(
        r'<path\s[^>]*d="M\s*([\d.]+)\s+([\d.]+)\s*\n?'
        r'L\s*([\d.]+)\s+([\d.]+)\s*\n?'
        r'L\s*([\d.]+)\s+([\d.]+)\s*\n?'
        r'L\s*([\d.]+)\s+([\d.]+)\s*\n?z\s*"[^>]*clip-path[^>]*/>'
    , re.DOTALL)

    content = svg_path.read_text(encoding="utf-8")
    cells = []
    for m in RECT_RE.finditer(content):
        xs = [float(m.group(i)) for i in (1, 3, 5, 7)]
        ys = [float(m.group(i)) for i in (2, 4, 6, 8)]
        x1, y1 = svg_to_wh(min(xs), max(ys))   # max SVG y → min wh y (Y flipped)
        x2, y2 = svg_to_wh(max(xs), min(ys))
        cells.append({
            "z_level": z_level,
            "x1_cm": x1, "y1_cm": y1,
            "x2_cm": x2, "y2_cm": y2,
        })

    return cells


def ingest_shelf_cells(
    data_dir: Path,
    session: Session,
    batch_size: int,
) -> int:
    """
    Parse Layout_Z{1-4}.0.svg and upsert into shelf_cells table.

    Idempotent: ON CONFLICT (z_level, x1_cm, y1_cm) DO NOTHING.
    Returns total number of rows processed.
    """
    svgs = sorted(data_dir.glob("Layout_Z*.svg"))
    if not svgs:
        logger.warning(
            f"No Layout_Z*.svg files found in {data_dir} — shelf_cells not populated"
        )
        return 0

    all_rows: list[dict] = []
    for svg_path in svgs:
        rows = _parse_svg_shelf_cells(svg_path)
        logger.info(f"  {svg_path.name}: {len(rows)} cells parsed")
        all_rows.extend(rows)

    _bulk_upsert(
        session, ShelfCell, all_rows,
        conflict_cols=["z_level", "x1_cm", "y1_cm"],
        batch_size=batch_size,
    )
    session.flush()
    logger.info(f"Shelf cells total: {len(all_rows)} rows upserted")
    return len(all_rows)


# ── Dry-run validation (no DB connection needed) ──────────

def dry_run_validation(data_dir: Path) -> None:
    """
    Parse and validate all 4 CSVs without opening a DB connection.
    Reports row counts, column names, operator codes, and spatial ranges.
    """
    logger.info("=" * 60)
    logger.info("[DRY RUN] Validating CSVs — no DB connection opened")
    logger.info("=" * 60)

    df_products = safe_read_csv(data_dir / "Product.csv")
    logger.info(f"  Products:          {df_products['Reference'].nunique():>8,} unique SKUs")

    df_locs = safe_read_csv(data_dir / "Storage_Location.csv")
    x_vals = pd.to_numeric(df_locs["x"], errors="coerce")
    y_vals = pd.to_numeric(df_locs["y"], errors="coerce")
    z_vals = pd.to_numeric(df_locs["z"], errors="coerce")
    logger.info(
        f"  Storage locations: {len(df_locs):>8,} rows | "
        f"x=[{x_vals.min():.0f},{x_vals.max():.0f}] cm | "
        f"y=[{y_vals.min():.0f},{y_vals.max():.0f}] cm | "
        f"z={sorted(z_vals.unique().tolist())}"
    )

    df_orders = safe_read_csv(data_dir / "Customer_Order.csv")
    unique_orders = pd.to_numeric(
        df_orders["orderNumber"], errors="coerce"
    ).nunique()
    ops_in_orders = sorted(df_orders["operator"].str.strip().unique())
    logger.info(f"  Customer orders:   {len(df_orders):>8,} rows "
                f"| {unique_orders:,} unique orders")
    logger.info(f"  Operators (orders): {ops_in_orders}")

    df_waves = safe_read_csv(data_dir / "Picking_Wave.csv")
    unique_waves = pd.to_numeric(
        df_waves["waveNumber"], errors="coerce"
    ).nunique()
    ops_in_waves = sorted(df_waves["operator"].str.strip().unique())
    logger.info(f"  Picking waves:     {len(df_waves):>8,} rows "
                f"| {unique_waves:,} unique waves")
    logger.info(f"  Operators (waves):  {ops_in_waves}")

    all_ops = set(ops_in_orders) | set(ops_in_waves)
    inactive = set(ops_in_orders) - set(ops_in_waves)
    logger.info(f"  Total operators: {len(all_ops)} "
                f"| Inactive (orders only): {sorted(inactive)}")
    logger.info("[DRY RUN] All CSVs valid — no data written to database")


# ── Main orchestrator ─────────────────────────────────────

def run_ingestion(
    data_dir: Path,
    batch_size: int,
) -> None:
    logger.info("=" * 60)
    logger.info("DTWO Data Ingestion Pipeline — LIVE RUN")
    logger.info(f"  data_dir   : {data_dir}")
    logger.info(f"  batch_size : {batch_size}")
    logger.info("=" * 60)

    # Pre-load both CSVs used across multiple passes to avoid re-reading
    df_orders_raw = safe_read_csv(data_dir / "Customer_Order.csv")
    df_waves_raw  = safe_read_csv(data_dir / "Picking_Wave.csv")

    with get_sync_session() as session:
        # PASS 1 — no FK dependencies
        logger.info("── PASS 1: operators, products, storage_locations")
        operator_map = ingest_operators(
            df_orders_raw, df_waves_raw, session, batch_size
        )
        product_map  = ingest_products(data_dir, session, batch_size)
        location_map = ingest_storage_locations(data_dir, session, batch_size)

        # PASS 2 — FK → operators
        logger.info("── PASS 2: customer_orders, picking_waves")
        order_map = ingest_customer_orders(
            data_dir, operator_map, session, batch_size
        )
        wave_map = ingest_picking_waves(
            data_dir, operator_map, session, batch_size
        )

        # PASS 3 — FK → orders + products
        logger.info("── PASS 3: order_lines")
        order_line_map = ingest_order_lines(
            data_dir, order_map, product_map, session, batch_size
        )

        # PASS 4 — FK → waves + order_lines + locations
        logger.info("── PASS 4: wave_assignments")
        ingest_wave_assignments(
            data_dir, wave_map, order_line_map,
            location_map, order_map, product_map,
            session, batch_size
        )

        # PASS 5 — navigation waypoints (no FK dependencies)
        # Derive path from data_dir — same folder as the other footwear CSVs.
        # Do NOT import from config here; config.FOOTWEAR_DATA_PATH may be set
        # to the Docker path (/app/datasets/...) via .env even in local runs.
        logger.info("── PASS 5: nav_waypoints")
        nav_csv = data_dir / "Support_Points_Navigation.csv"
        ingest_nav_waypoints(nav_csv, session, batch_size)

        # PASS 6 — shelf cells from SVG files (no FK dependencies)
        logger.info("── PASS 6: shelf_cells (SVG layout parsing)")
        ingest_shelf_cells(data_dir, session, batch_size)

        session.commit()
        logger.info("Transaction committed successfully")

    logger.info("Ingestion complete")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="DTWO Data Ingestion Pipeline"
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("../../datasets/footwear_warehouse"),
        help="Path to folder containing the 4 CSVs "
             "(Docker default: /app/data/footwear_warehouse)",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=500,
        help="Rows per bulk insert batch (default: 500)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Parse and validate CSVs only — no DB connection opened",
    )
    args = parser.parse_args()

    if not args.data_dir.exists():
        logger.error(f"data-dir not found: {args.data_dir}")
        sys.exit(1)

    if args.dry_run:
        dry_run_validation(args.data_dir)
    else:
        run_ingestion(data_dir=args.data_dir, batch_size=args.batch_size)


if __name__ == "__main__":
    main()
