"""
Unit tests for simulation/warehouse_graph.py — DB-based nav waypoint loading.

Tests:
  - _load_nav_waypoints_from_db() raises RuntimeError when table is empty
  - _load_nav_waypoints_from_db() returns correct dict from mock rows
  - build_graph(session) with mock data produces a graph with correct
    node types and edge structure
  - build_graph(session) raises RuntimeError when nav_waypoints is empty

Note: load_nav_waypoints() (CSV parsing) is tested implicitly via ingest.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest


# ── Helpers ───────────────────────────────────────────────────────────────────

def _make_nav_row(label: str, x: float, y: float) -> MagicMock:
    """Return a mock NavigationWaypoint ORM row."""
    row = MagicMock()
    row.label = label
    row.x_cm  = x
    row.y_cm  = y
    row.corridor = label.split("-")[0]
    return row


def _make_loc_row(
    original_location: str,
    x_cm: float,
    y_cm: float,
    z_cm: float = 1.0,
    loc_id: int = 1,
) -> MagicMock:
    """Return a mock StorageLocation ORM row."""
    loc = MagicMock()
    loc.original_location = original_location
    loc.x_cm  = x_cm
    loc.y_cm  = y_cm
    loc.z_cm  = z_cm
    loc.id    = loc_id
    return loc


# ── Tests: _load_nav_waypoints_from_db ────────────────────────────────────────

class TestLoadNavWaypointsFromDB:

    def test_raises_runtime_error_when_table_empty(self):
        """Empty nav_waypoints table raises RuntimeError with clear message."""
        from simulation.warehouse_graph import _load_nav_waypoints_from_db

        session = MagicMock()
        session.query.return_value.all.return_value = []

        with pytest.raises(RuntimeError, match="nav_waypoints table is empty"):
            _load_nav_waypoints_from_db(session)

    def test_returns_correct_dict(self):
        """Returns {label: (x_cm, y_cm)} for all rows in table."""
        from simulation.warehouse_graph import _load_nav_waypoints_from_db

        rows = [
            _make_nav_row("LC-01", 66.0,  45.0),
            _make_nav_row("CC-01", 403.0, 45.0),
            _make_nav_row("RC-01", 686.0, 45.0),
        ]
        session = MagicMock()
        session.query.return_value.all.return_value = rows

        result = _load_nav_waypoints_from_db(session)

        assert result == {
            "LC-01": (66.0,  45.0),
            "CC-01": (403.0, 45.0),
            "RC-01": (686.0, 45.0),
        }

    def test_returns_empty_label_handling(self):
        """Single row produces a single-entry dict."""
        from simulation.warehouse_graph import _load_nav_waypoints_from_db

        rows = [_make_nav_row("LC-07", 66.0, 200.0)]
        session = MagicMock()
        session.query.return_value.all.return_value = rows

        result = _load_nav_waypoints_from_db(session)

        assert len(result) == 1
        assert result["LC-07"] == (66.0, 200.0)


# ── Tests: build_graph ────────────────────────────────────────────────────────

class TestBuildGraph:

    def _make_session(self, nav_rows, loc_rows):
        """Mock session whose query().all() routes by model class."""
        from db.models import NavigationWaypoint, StorageLocation

        session = MagicMock()

        def _query_side_effect(model_class):
            q = MagicMock()
            if model_class is NavigationWaypoint:
                q.all.return_value = nav_rows
            elif model_class is StorageLocation:
                q.all.return_value = loc_rows
            else:
                q.all.return_value = []
            return q

        session.query.side_effect = _query_side_effect
        return session

    def test_raises_when_nav_waypoints_empty(self):
        """build_graph raises RuntimeError when nav_waypoints table is empty."""
        from simulation.warehouse_graph import build_graph

        session = self._make_session(nav_rows=[], loc_rows=[])

        with pytest.raises(RuntimeError, match="nav_waypoints table is empty"):
            build_graph(session)

    def test_graph_contains_nav_nodes(self):
        """Nav waypoint labels become graph nodes with node_type='nav'."""
        import networkx as nx
        from simulation.warehouse_graph import build_graph

        nav_rows = [
            _make_nav_row("LC-01", 66.0,  100.0),
            _make_nav_row("LC-02", 66.0,  200.0),
        ]
        loc_rows = [
            _make_loc_row("A-01-01", 86.0,  100.0, loc_id=1),
            _make_loc_row("A-01-02", 86.0,  150.0, loc_id=2),
        ]
        session = self._make_session(nav_rows, loc_rows)

        G = build_graph(session)

        assert isinstance(G, nx.Graph)
        assert "LC-01" in G
        assert "LC-02" in G
        assert G.nodes["LC-01"]["node_type"] == "nav"

    def test_graph_contains_loc_nodes(self):
        """Storage location original_locations become graph nodes with node_type='loc'."""
        from simulation.warehouse_graph import build_graph

        nav_rows = [_make_nav_row("LC-01", 66.0, 100.0)]
        loc_rows = [
            _make_loc_row("A-01-01", 86.0, 100.0, loc_id=1),
            _make_loc_row("A-01-02", 86.0, 200.0, loc_id=2),
        ]
        session = self._make_session(nav_rows, loc_rows)

        G = build_graph(session)

        assert "A-01-01" in G
        assert G.nodes["A-01-01"]["node_type"] == "loc"

    def test_aisle_locs_connected_by_edge(self):
        """Two locations in the same aisle are connected by an 'aisle' edge."""
        from simulation.warehouse_graph import build_graph

        nav_rows = [_make_nav_row("LC-01", 66.0, 100.0)]
        loc_rows = [
            _make_loc_row("A-01-01", 86.0, 100.0, loc_id=1),
            _make_loc_row("A-01-02", 86.0, 200.0, loc_id=2),
        ]
        session = self._make_session(nav_rows, loc_rows)

        G = build_graph(session)

        assert G.has_edge("A-01-01", "A-01-02")
        edge_data = G["A-01-01"]["A-01-02"]
        assert edge_data["edge_type"] == "aisle"
        assert edge_data["weight"] == pytest.approx(100.0, abs=0.1)
