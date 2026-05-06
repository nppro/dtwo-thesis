"""
Unit tests for SVG parsing and ShelfCell schema.
Session S15c — no DB connection required.
"""
from pathlib import Path
import pytest

# ── Test 1: SVG parser produces correct count ──────────────────────────────────

def test_parse_svg_z1_returns_846_cells():
    """Z1 SVG must yield exactly 846 shelf cells."""
    from scripts.ingest import _parse_svg_shelf_cells
    svg = Path("project/datasets/footwear_warehouse/Layout_Z1.0.svg")
    if not svg.exists():
        pytest.skip("SVG file not available in this environment")
    cells = _parse_svg_shelf_cells(svg)
    assert len(cells) == 846, f"Expected 846, got {len(cells)}"


def test_parse_svg_z2_returns_846_cells():
    from scripts.ingest import _parse_svg_shelf_cells
    svg = Path("project/datasets/footwear_warehouse/Layout_Z2.0.svg")
    if not svg.exists():
        pytest.skip("SVG file not available")
    cells = _parse_svg_shelf_cells(svg)
    assert len(cells) == 846


def test_parse_svg_z3_returns_301_cells():
    from scripts.ingest import _parse_svg_shelf_cells
    svg = Path("project/datasets/footwear_warehouse/Layout_Z3.0.svg")
    if not svg.exists():
        pytest.skip("SVG file not available")
    cells = _parse_svg_shelf_cells(svg)
    assert len(cells) == 301


def test_parse_svg_z4_returns_299_cells():
    from scripts.ingest import _parse_svg_shelf_cells
    svg = Path("project/datasets/footwear_warehouse/Layout_Z4.0.svg")
    if not svg.exists():
        pytest.skip("SVG file not available")
    cells = _parse_svg_shelf_cells(svg)
    assert len(cells) == 299


# ── Test 2: z_level extracted correctly from filename ─────────────────────────

def test_z_level_extracted_correctly():
    from scripts.ingest import _parse_svg_shelf_cells
    svg = Path("project/datasets/footwear_warehouse/Layout_Z3.0.svg")
    if not svg.exists():
        pytest.skip("SVG file not available")
    cells = _parse_svg_shelf_cells(svg)
    assert all(c["z_level"] == 3 for c in cells), "All cells in Z3 should have z_level=3"


# ── Test 3: Coordinate ranges within warehouse bounds ─────────────────────────

def test_cell_coords_within_warehouse_bounds():
    from scripts.ingest import _parse_svg_shelf_cells
    svg = Path("project/datasets/footwear_warehouse/Layout_Z1.0.svg")
    if not svg.exists():
        pytest.skip("SVG file not available")
    cells = _parse_svg_shelf_cells(svg)
    for c in cells:
        assert 50 <= c["x1_cm"] <= 700, f"x1_cm={c['x1_cm']} out of bounds"
        assert 50 <= c["x2_cm"] <= 700, f"x2_cm={c['x2_cm']} out of bounds"
        assert -100 <= c["y1_cm"] <= 1500, f"y1_cm={c['y1_cm']} out of bounds"
        assert c["x1_cm"] < c["x2_cm"], "x1 must be less than x2"
        assert c["y1_cm"] < c["y2_cm"], "y1 must be less than y2"


# ── Test 4: Schema validation ──────────────────────────────────────────────────

def test_shelf_cell_schema_validates():
    from api.schemas import ShelfCellSchema
    c = ShelfCellSchema(x1=122.0, y1=33.0, x2=134.8, y2=61.1)
    assert c.x1 < c.x2
    assert c.y1 < c.y2


def test_cells_response_schema_validates():
    from api.schemas import WarehouseCellsResponse, CellsMetaSchema, ShelfCellSchema, NavWaypointSchema
    resp = WarehouseCellsResponse(
        meta=CellsMetaSchema(
            wh_x_range=(86.0, 666.0),
            wh_y_range=(0.0, 1440.0),
            level_heights_cm={"1": 0.0, "2": 30.0, "3": 60.0, "4": 90.0},
            shelf_height_cm=25.0,
        ),
        cells={
            "1": [ShelfCellSchema(x1=100.0, y1=33.0, x2=112.8, y2=61.1)],
            "2": [], "3": [], "4": [],
        },
        waypoints=[NavWaypointSchema(label="LC-01", x=66.0, y=-29.0, corridor="LC")],
    )
    assert len(resp.cells["1"]) == 1
    assert resp.waypoints[0].label == "LC-01"
    assert resp.meta.shelf_height_cm == 25.0


# ── Test 5: ORM model exists and has correct columns ──────────────────────────

def test_shelf_cell_orm_model():
    from db.models import ShelfCell
    cols = {c.key for c in ShelfCell.__table__.columns}
    assert "id" in cols
    assert "z_level" in cols
    assert "x1_cm" in cols
    assert "y1_cm" in cols
    assert "x2_cm" in cols
    assert "y2_cm" in cols


def test_shelf_cell_in_db_init_exports():
    from db import ShelfCell
    assert ShelfCell is not None


# ── Test 6: No SVGs → warning, not crash ─────────────────────────────────────

def test_ingest_shelf_cells_no_svgs_returns_zero(tmp_path):
    """Empty data_dir should return 0 without crashing."""
    from unittest.mock import MagicMock, patch
    from scripts.ingest import ingest_shelf_cells

    session = MagicMock()
    with patch("scripts.ingest._bulk_upsert") as mock_upsert:
        result = ingest_shelf_cells(tmp_path, session, batch_size=500)
    assert result == 0
    mock_upsert.assert_not_called()
