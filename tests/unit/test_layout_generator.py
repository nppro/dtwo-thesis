"""
Unit tests for simulation/layout_generator.py
==============================================
Six tests — no DB, no Docker required.

Run with:
    cd project/codebase
    pytest tests/unit/test_layout_generator.py -v
"""
import random
import pytest
import networkx as nx

from simulation.layout_generator import (
    LayoutConfig,
    build_synthetic_graph,
    generate_synthetic_wave,
    get_all_loc_labels,
    make_synthetic_aisle_segment_map,
)
from agents.routing import DEPOT


# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture
def small_config() -> LayoutConfig:
    """6-aisle, 0-cross-aisle, 2-corridor baseline config."""
    return LayoutConfig(n_aisles=6, n_cross_aisles=0, n_corridors=2)


@pytest.fixture
def small_graph(small_config: LayoutConfig) -> nx.Graph:
    return build_synthetic_graph(small_config)


@pytest.fixture
def cross0_config() -> LayoutConfig:
    return LayoutConfig(n_aisles=12, n_cross_aisles=0, n_corridors=3)


@pytest.fixture
def cross4_config() -> LayoutConfig:
    return LayoutConfig(n_aisles=12, n_cross_aisles=4, n_corridors=3)


@pytest.fixture
def cross0_graph(cross0_config: LayoutConfig) -> nx.Graph:
    return build_synthetic_graph(cross0_config)


@pytest.fixture
def cross4_graph(cross4_config: LayoutConfig) -> nx.Graph:
    return build_synthetic_graph(cross4_config)


# ── Test 1: Correct loc node count ───────────────────────────────────────────

def test_graph_has_correct_node_count(small_config: LayoutConfig, small_graph: nx.Graph) -> None:
    """
    Number of "loc" nodes must equal n_aisles × locs_per_aisle.
    """
    loc_nodes = [
        n for n, d in small_graph.nodes(data=True)
        if d.get("node_type") == "loc"
    ]
    expected = small_config.n_aisles * small_config.locs_per_aisle
    assert len(loc_nodes) == expected, (
        f"Expected {expected} loc nodes, got {len(loc_nodes)}"
    )


# ── Test 2: All loc nodes have valid coordinates ───────────────────────────────

def test_all_loc_nodes_have_coords(small_graph: nx.Graph) -> None:
    """
    Every "loc" node must have x, y, z attributes; x > 0, y >= 0.
    """
    loc_nodes = [
        (n, d) for n, d in small_graph.nodes(data=True)
        if d.get("node_type") == "loc"
    ]
    assert len(loc_nodes) > 0, "No loc nodes found in graph"

    for label, data in loc_nodes:
        assert "x" in data,  f"Node {label!r} missing 'x' attribute"
        assert "y" in data,  f"Node {label!r} missing 'y' attribute"
        assert "z" in data,  f"Node {label!r} missing 'z' attribute"
        assert data["x"] > 0,  f"Node {label!r} has x={data['x']} (expected > 0)"
        assert data["y"] >= 0, f"Node {label!r} has y={data['y']} (expected >= 0)"


# ── Test 3: Aisle edges have correct type and positive weight ─────────────────

def test_aisle_edges_have_correct_type(small_graph: nx.Graph) -> None:
    """
    All within-aisle edges must have edge_type='aisle' and weight > 0.
    """
    aisle_edges = [
        (u, v, d) for u, v, d in small_graph.edges(data=True)
        if d.get("edge_type") == "aisle"
    ]
    assert len(aisle_edges) > 0, "No 'aisle' edges found in graph"

    for u, v, data in aisle_edges:
        assert data.get("weight", 0) > 0, (
            f"Aisle edge ({u!r}, {v!r}) has non-positive weight {data.get('weight')}"
        )


# ── Test 4: DEPOT node exists ─────────────────────────────────────────────────

def test_depot_node_exists(small_graph: nx.Graph) -> None:
    """
    DEPOT node ("LC-01") must exist in the graph as a 'nav' node.
    """
    assert DEPOT in small_graph.nodes, (
        f"DEPOT node {DEPOT!r} not found in graph. "
        f"Nav nodes present: {[n for n, d in small_graph.nodes(data=True) if d.get('node_type')=='nav']}"
    )
    assert small_graph.nodes[DEPOT].get("node_type") == "nav", (
        f"DEPOT node {DEPOT!r} should have node_type='nav', "
        f"got {small_graph.nodes[DEPOT].get('node_type')!r}"
    )


# ── Test 5: Cross-aisles increase edge count ──────────────────────────────────

def test_cross_aisles_increase_edge_count(
    cross0_graph: nx.Graph, cross4_graph: nx.Graph
) -> None:
    """
    A graph with 4 cross-aisles must have strictly more edges than one with 0.
    """
    edges_0 = cross0_graph.number_of_edges()
    edges_4 = cross4_graph.number_of_edges()
    assert edges_4 > edges_0, (
        f"Expected more edges with 4 cross-aisles ({edges_4}) "
        f"than with 0 cross-aisles ({edges_0})"
    )


# ── Test 6: Synthetic wave coverage ──────────────────────────────────────────

def test_synthetic_wave_coverage() -> None:
    """
    All wa.original_location values in a generated wave must be valid
    loc node labels in the corresponding graph.
    """
    cfg = LayoutConfig(n_aisles=8, n_cross_aisles=1, n_corridors=2)
    G   = build_synthetic_graph(cfg)
    rng = random.Random(99)

    was, plm, oim, qm = generate_synthetic_wave(cfg, n_picks=15, rng=rng)

    graph_nodes = set(G.nodes())
    for wa in was:
        assert wa.original_location in graph_nodes, (
            f"WA location {wa.original_location!r} not found in graph nodes"
        )
        # Confirm it's specifically a loc node (not a nav waypoint)
        assert G.nodes[wa.original_location].get("node_type") == "loc", (
            f"WA location {wa.original_location!r} is not a 'loc' node"
        )
