"""
Unit tests for agents/routing.py — S09
=======================================
Tests for:
  1. s_shape_route     — direction alternation (even↑ / odd↓)
  2. largest_gap_route — all picks covered exactly once
  3. largest_gap_route — single-aisle ordering by gap
  4. inflate_graph_weights — flagged aisle edges inflated; corridor unchanged
  5. inflate_graph_weights — original G not modified in-place

No DB required.  All tests use in-memory networkx.Graph stubs.

Run:
    pytest tests/unit/test_routing.py -v
"""
from __future__ import annotations

import pytest
import networkx as nx

# Add project/codebase to path so imports work from the tests directory
import sys as _sys
from pathlib import Path
_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from agents.routing import (
    DEPOT,
    PickLocation,
    inflate_graph_weights,
    largest_gap_route,
    s_shape_route,
)


# ── Shared test fixtures ───────────────────────────────────────────────────────

def _make_pick(loc: str, x: float, y: float, aisle: str = "") -> PickLocation:
    """Convenience factory for PickLocation test objects."""
    return PickLocation(original_location=loc, x_cm=x, y_cm=y, aisle_label=aisle or loc.rsplit("-", 1)[0])


def _make_aisle_graph() -> nx.Graph:
    """
    Minimal warehouse graph for inflate_graph_weights tests.

    Layout (5 nodes):
        A-01  ---aisle---  A-02       (edge_type="aisle", weight=100)
        A-02  ---aisle---  A-03       (edge_type="aisle", weight=100)
        A-01  ---corridor_entry--- LC-01  (edge_type="corridor_entry", weight=50)
        LC-01 ---corridor--- LC-02    (edge_type="corridor", weight=80)

    Aisle label for A-xx nodes: "A"
    """
    G = nx.Graph()

    # Storage location nodes (aisle "A")
    G.add_node("A-01", node_type="loc", x=100.0, y=10.0)
    G.add_node("A-02", node_type="loc", x=100.0, y=50.0)
    G.add_node("A-03", node_type="loc", x=100.0, y=90.0)
    # Nav nodes
    G.add_node("LC-01", node_type="nav", x=66.0, y=10.0)
    G.add_node("LC-02", node_type="nav", x=66.0, y=90.0)

    # Aisle edges (edge_type="aisle")
    G.add_edge("A-01", "A-02", weight=100.0, edge_type="aisle")
    G.add_edge("A-02", "A-03", weight=100.0, edge_type="aisle")

    # Corridor entry (edge_type="corridor_entry") — should NOT be inflated
    G.add_edge("A-01", "LC-01", weight=50.0, edge_type="corridor_entry")

    # Corridor (edge_type="corridor") — should NOT be inflated
    G.add_edge("LC-01", "LC-02", weight=80.0, edge_type="corridor")

    return G


# ── Test 1 — s_shape_route alternates direction ────────────────────────────────

class TestSShapeRoute:
    def test_s_shape_route_alternates_direction(self):
        """
        Even-indexed aisles (0, 2, …) must visit picks bottom→top (ascending y_cm).
        Odd-indexed aisles (1, 3, …) must visit picks top→bottom (descending y_cm).

        Three aisles:
          aisle "P" x=100 — index 0 → ascending y
          aisle "Q" x=200 — index 1 → descending y
          aisle "R" x=300 — index 2 → ascending y
        """
        picks = [
            # aisle "P" (x=100) — three picks at y=10,30,50
            _make_pick("P-01", x=100, y=10),
            _make_pick("P-02", x=100, y=30),
            _make_pick("P-03", x=100, y=50),
            # aisle "Q" (x=200) — three picks at y=10,30,50
            _make_pick("Q-01", x=200, y=10),
            _make_pick("Q-02", x=200, y=30),
            _make_pick("Q-03", x=200, y=50),
            # aisle "R" (x=300) — three picks at y=10,30,50
            _make_pick("R-01", x=300, y=10),
            _make_pick("R-02", x=300, y=30),
            _make_pick("R-03", x=300, y=50),
        ]

        route = s_shape_route(picks)

        # Must cover all 9 locations exactly once
        assert set(route) == {"P-01", "P-02", "P-03",
                               "Q-01", "Q-02", "Q-03",
                               "R-01", "R-02", "R-03"}

        # Find index of each location in route
        idx = {loc: route.index(loc) for loc in route}

        # Aisle P (index 0, even) — ascending: P-01 < P-02 < P-03
        assert idx["P-01"] < idx["P-02"] < idx["P-03"], \
            "Aisle P (even) should be visited bottom→top"

        # Aisle Q (index 1, odd) — descending: Q-03 < Q-02 < Q-01
        assert idx["Q-03"] < idx["Q-02"] < idx["Q-01"], \
            "Aisle Q (odd) should be visited top→bottom"

        # Aisle R (index 2, even) — ascending: R-01 < R-02 < R-03
        assert idx["R-01"] < idx["R-02"] < idx["R-03"], \
            "Aisle R (even) should be visited bottom→top"

    def test_s_shape_route_empty_input(self):
        """Edge case: empty pick list returns empty route."""
        assert s_shape_route([]) == []


# ── Test 2 — largest_gap_route covers all picks exactly once ───────────────────

class TestLargestGapRouteCoverage:
    def test_largest_gap_route_covers_all_picks(self):
        """
        All input pick locations must appear exactly once in the output route.

        Uses two aisles with varied y-positions to exercise the gap logic.
        """
        picks = [
            # aisle "A" (x=100) — picks with a large gap between y=30 and y=80
            _make_pick("A-01", x=100, y=10),
            _make_pick("A-02", x=100, y=30),
            _make_pick("A-03", x=100, y=80),   # gap = 50 between A-02 and A-03
            _make_pick("A-04", x=100, y=90),
            # aisle "B" (x=200) — picks with a large gap between y=20 and y=70
            _make_pick("B-01", x=200, y=10),
            _make_pick("B-02", x=200, y=20),
            _make_pick("B-03", x=200, y=70),   # gap = 50 between B-02 and B-03
            _make_pick("B-04", x=200, y=80),
        ]

        route = largest_gap_route(picks)

        expected_locations = {p.original_location for p in picks}
        assert set(route) == expected_locations, \
            "All pick locations must appear in the route"
        assert len(route) == len(expected_locations), \
            "Each pick location must appear exactly once (no duplicates)"


# ── Test 3 — largest_gap_route single-aisle gap ordering ─────────────────────

class TestLargestGapRouteSingleAisle:
    def test_largest_gap_route_single_aisle(self):
        """
        Single aisle with a clear largest gap:
          y-positions: 10, 20, 80, 90
          Gaps: 10 (10→20), 60 (20→80), 10 (80→90)
          Largest gap between 20 and 80.
          Expected: traverse below gap (y≤20) bottom→top, then above gap (y≥80) top→bottom.
          Route order: A-01, A-02, A-04, A-03
        """
        picks = [
            _make_pick("A-01", x=100, y=10),
            _make_pick("A-02", x=100, y=20),
            _make_pick("A-03", x=100, y=80),
            _make_pick("A-04", x=100, y=90),
        ]

        route = largest_gap_route(picks)

        # Below-gap: A-01 (y=10), A-02 (y=20) — ascending
        # Above-gap: A-04 (y=90), A-03 (y=80) — descending
        assert route == ["A-01", "A-02", "A-04", "A-03"], \
            f"Expected ['A-01','A-02','A-04','A-03'], got {route}"

    def test_largest_gap_route_single_pick(self):
        """Edge case: single pick per aisle — route contains just that pick."""
        picks = [_make_pick("A-01", x=100, y=50)]
        route = largest_gap_route(picks)
        assert route == ["A-01"]

    def test_largest_gap_route_empty(self):
        """Edge case: empty picks returns empty route."""
        assert largest_gap_route([]) == []


# ── Test 4 — inflate_graph_weights inflates flagged aisle edges only ──────────

class TestInflateGraphWeightsFlaggedEdges:
    def test_inflate_graph_weights_raises_flagged_edges(self):
        """
        Flagged aisle edges (edge_type="aisle", prob ≥ 0.5) must have
        weight × inflation_factor.  Corridor and corridor_entry edges unchanged.
        """
        G = _make_aisle_graph()

        # Flag aisle "A" (all A-xx edges) with probability 0.8 ≥ 0.5
        aisle_block_probs = {"A": 0.8}
        inflation_factor  = 3.0
        threshold         = 0.5

        G_inf = inflate_graph_weights(G, aisle_block_probs, inflation_factor, threshold)

        # Aisle edges A-01—A-02 and A-02—A-03 should be inflated
        assert G_inf["A-01"]["A-02"]["weight"] == pytest.approx(100.0 * 3.0), \
            "Aisle edge A-01—A-02 should be inflated by 3×"
        assert G_inf["A-02"]["A-03"]["weight"] == pytest.approx(100.0 * 3.0), \
            "Aisle edge A-02—A-03 should be inflated by 3×"

        # Corridor_entry edge A-01—LC-01 must NOT be inflated
        assert G_inf["A-01"]["LC-01"]["weight"] == pytest.approx(50.0), \
            "Corridor_entry edge A-01—LC-01 must NOT be inflated"

        # Corridor edge LC-01—LC-02 must NOT be inflated
        assert G_inf["LC-01"]["LC-02"]["weight"] == pytest.approx(80.0), \
            "Corridor edge LC-01—LC-02 must NOT be inflated"

    def test_inflate_graph_weights_unflagged_aisle_unchanged(self):
        """
        An aisle with probability below threshold must NOT have its edges inflated.
        """
        G = _make_aisle_graph()

        # Aisle "A" has probability 0.3 < 0.5 threshold — not flagged
        aisle_block_probs = {"A": 0.3}
        G_inf = inflate_graph_weights(G, aisle_block_probs, inflation_factor=3.0, threshold=0.5)

        # Aisle edges should remain at original weight
        assert G_inf["A-01"]["A-02"]["weight"] == pytest.approx(100.0), \
            "Unflagged aisle edge should remain unchanged"
        assert G_inf["A-02"]["A-03"]["weight"] == pytest.approx(100.0), \
            "Unflagged aisle edge should remain unchanged"


# ── Test 5 — inflate_graph_weights does not modify original G ─────────────────

class TestInflateGraphWeightsImmutability:
    def test_inflate_graph_weights_does_not_modify_original(self):
        """
        The original graph G must be unchanged after inflate_graph_weights() returns.
        Ensures G.copy() is used internally and no in-place mutation occurs.
        """
        G = _make_aisle_graph()

        # Record original edge weights before calling inflate_graph_weights
        original_weights: dict[tuple, float] = {
            (u, v): data["weight"]
            for u, v, data in G.edges(data=True)
        }

        # Flag aisle "A" aggressively
        aisle_block_probs = {"A": 0.95}
        _G_inf = inflate_graph_weights(G, aisle_block_probs, inflation_factor=5.0)

        # Original G must be unchanged
        for (u, v), original_weight in original_weights.items():
            current_weight = G[u][v]["weight"]
            assert current_weight == pytest.approx(original_weight), (
                f"Original G was mutated: edge ({u}, {v}) "
                f"changed from {original_weight} to {current_weight}"
            )

    def test_inflate_graph_weights_returns_new_graph(self):
        """Returned graph must be a different object from the input G."""
        G = _make_aisle_graph()
        G_inf = inflate_graph_weights(G, {"A": 0.9}, inflation_factor=2.0)
        assert G_inf is not G, "inflate_graph_weights must return a new graph object"
