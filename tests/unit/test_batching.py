"""
DTWO Unit Tests — Order Batching Module (S08)
=============================================
Six pytest unit tests covering all four RQ2 ablation batching conditions.

All DB calls are mocked via unittest.mock — no Docker or PostgreSQL required.

Test stubs
----------
StubWA simulates a WaveAssignment with the minimal attributes needed:
  id, quantity_to_pick, original_location

CongestionPredictor is replaced with unittest.mock.MagicMock; the caller
controls what predict_proba() returns via side_effect or return_value.

networkx.Graph stubs are either real minimal graphs (5 nodes, 4 edges)
or MagicMock (for tests that exercise non-graph code paths).

Run:
    pytest tests/unit/test_batching.py -v
"""
from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import networkx as nx
import pytest

# ── Path setup ────────────────────────────────────────────────────────────────
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agents.batching import (
    TROLLEY_CAPACITY,
    AisleFeatures,
    Batch,
    compute_aisle_features_snapshot,
    form_congestion_aware_batches,
    form_fcfs_batches,
    form_posthoc_penalty_batches,
    form_static_penalty_batches,
)


# ── Test stub — lightweight WaveAssignment replacement ────────────────────────

@dataclass
class StubWA:
    """
    Minimal WaveAssignment stub for unit tests.

    Attributes match what the batching functions read at runtime:
      id               — unique integer identifier
      quantity_to_pick — items to pick (contributes to TROLLEY_CAPACITY)
      original_location— e.g. "A-14-003"; aisle derived by rsplit("-", 1)[0]
    """
    id: int
    quantity_to_pick: int
    original_location: str


# ── Aisle feature factory ─────────────────────────────────────────────────────

def _make_aisle_features(
    historical_blocking_rate: float = 0.1,
    occupancy: int = 0,
    wave_size: int = 10,
    sku_density: float = 0.5,
    cross_aisle_proximity: float = 100.0,
    time_since_release_s: float = 0.0,
    active_pickers_radius: int = 0,
) -> AisleFeatures:
    return AisleFeatures(
        occupancy=occupancy,
        wave_size=wave_size,
        time_since_release_s=time_since_release_s,
        active_pickers_radius=active_pickers_radius,
        sku_density=sku_density,
        cross_aisle_proximity=cross_aisle_proximity,
        historical_blocking_rate=historical_blocking_rate,
    )


# ── Minimal warehouse graph for CW savings tests ──────────────────────────────

def _build_minimal_graph() -> nx.Graph:
    """
    A small 5-node graph that represents:
        LC-01 (depot) — A-01-001 — B-01-001 — C-01-001
                                 └─ A-02-001

    Edge weights represent travel distance (cm) — integers for reproducibility.
    """
    G = nx.Graph()
    G.add_node("LC-01",    x=66.0,  y=-29.0)
    G.add_node("A-01-001", x=100.0, y=100.0)
    G.add_node("A-02-001", x=100.0, y=200.0)
    G.add_node("B-01-001", x=200.0, y=100.0)
    G.add_node("C-01-001", x=300.0, y=100.0)

    G.add_edge("LC-01",    "A-01-001", weight=150.0)
    G.add_edge("A-01-001", "A-02-001", weight=100.0)
    G.add_edge("A-01-001", "B-01-001", weight=100.0)
    G.add_edge("B-01-001", "C-01-001", weight=100.0)
    return G


# ─────────────────────────────────────────────────────────────────────────────
# TEST 1 — FCFS: no batch exceeds TROLLEY_CAPACITY
# ─────────────────────────────────────────────────────────────────────────────

class TestFCFSTrolleyCapacity:
    """Condition (a): form_fcfs_batches respects TROLLEY_CAPACITY."""

    def test_fcfs_batches_respect_trolley_capacity(self) -> None:
        """
        No batch in form_fcfs_batches() output exceeds TROLLEY_CAPACITY items.

        Creates 30 WAs each with quantity=3 (total 90 items).
        TROLLEY_CAPACITY=27: each batch holds at most 9 picks of qty=3.
        """
        was = [StubWA(id=i, quantity_to_pick=3, original_location=f"A-01-{i:03d}") for i in range(30)]
        batches = form_fcfs_batches(was)

        assert len(batches) > 0, "Expected at least one batch"
        for idx, b in enumerate(batches):
            assert b.total_quantity <= TROLLEY_CAPACITY, (
                f"Batch {idx} total_quantity={b.total_quantity} exceeds "
                f"TROLLEY_CAPACITY={TROLLEY_CAPACITY}"
            )

        # Coverage check — no picks dropped
        all_ids = {wa_id for b in batches for wa_id in b.wave_assignment_ids}
        expected_ids = {wa.id for wa in was}
        assert all_ids == expected_ids, "Some WaveAssignment IDs were dropped"


# ─────────────────────────────────────────────────────────────────────────────
# TEST 2 — ML-predictive: no batch exceeds TROLLEY_CAPACITY
# ─────────────────────────────────────────────────────────────────────────────

class TestMLPredictiveTrolleyCapacity:
    """Condition (d): form_congestion_aware_batches respects TROLLEY_CAPACITY."""

    def test_congestion_aware_batches_respect_trolley_capacity(self) -> None:
        """
        No batch in form_congestion_aware_batches() output exceeds TROLLEY_CAPACITY.

        Uses a small warehouse graph with 4 pick locations + DEPOT.
        Predictor returns a fixed low probability so congestion penalty is small,
        ensuring savings-based merges dominate — capacity constraint must still hold.
        """
        was = [
            StubWA(id=1, quantity_to_pick=10, original_location="A-01-001"),
            StubWA(id=2, quantity_to_pick=9,  original_location="A-01-002"),
            StubWA(id=3, quantity_to_pick=8,  original_location="B-01-001"),
            StubWA(id=4, quantity_to_pick=7,  original_location="C-01-001"),
            StubWA(id=5, quantity_to_pick=6,  original_location="A-02-001"),
            StubWA(id=6, quantity_to_pick=5,  original_location="B-01-002"),
        ]

        aisle_features = {
            "A-01": _make_aisle_features(historical_blocking_rate=0.1),
            "A-02": _make_aisle_features(historical_blocking_rate=0.1),
            "B-01": _make_aisle_features(historical_blocking_rate=0.1),
            "C-01": _make_aisle_features(historical_blocking_rate=0.1),
        }

        predictor = MagicMock()
        predictor.predict_proba.return_value = 0.1   # low congestion risk

        # Extend graph to include all pick locations
        G = _build_minimal_graph()
        G.add_node("A-01-002", x=100.0, y=150.0)
        G.add_node("B-01-002", x=200.0, y=150.0)
        G.add_edge("A-01-001", "A-01-002", weight=50.0)
        G.add_edge("B-01-001", "B-01-002", weight=50.0)
        G.add_edge("LC-01",    "A-01-002", weight=180.0)

        batches = form_congestion_aware_batches(
            wave_assignments=was,
            predictor=predictor,
            aisle_features=aisle_features,
            G=G,
            penalty_weight=0.5,
        )

        assert len(batches) > 0, "Expected at least one batch"
        for idx, b in enumerate(batches):
            assert b.total_quantity <= TROLLEY_CAPACITY, (
                f"Batch {idx} total_quantity={b.total_quantity} exceeds "
                f"TROLLEY_CAPACITY={TROLLEY_CAPACITY}"
            )


# ─────────────────────────────────────────────────────────────────────────────
# TEST 3 — ML-predictive: all picks covered (no drops, no duplicates)
# ─────────────────────────────────────────────────────────────────────────────

class TestMLPredictiveCoverage:
    """Condition (d): every WaveAssignment ID appears in exactly one batch."""

    def test_congestion_aware_batches_cover_all_picks(self) -> None:
        """
        Total WaveAssignment IDs across all batches equals input WA count.

        No picks are dropped, and no WA ID appears in more than one batch.
        Uses 20 WAs with varying quantities and two aisles.
        """
        was = [
            StubWA(
                id=i,
                quantity_to_pick=(i % 5) + 1,   # quantities 1-5
                original_location=f"{'A' if i % 2 == 0 else 'B'}-01-{i:03d}",
            )
            for i in range(1, 21)
        ]

        aisle_features = {
            "A-01": _make_aisle_features(historical_blocking_rate=0.2, wave_size=20),
            "B-01": _make_aisle_features(historical_blocking_rate=0.3, wave_size=20),
        }

        predictor = MagicMock()
        predictor.predict_proba.return_value = 0.2

        # Build graph with nodes for all pick locations
        G = nx.Graph()
        G.add_node("LC-01", x=66.0, y=-29.0)
        for wa in was:
            G.add_node(wa.original_location, x=float(100 + (wa.id * 10)), y=100.0)
            G.add_edge("LC-01", wa.original_location, weight=float(100 + wa.id * 5))

        # Add edges between all pairs (fully connected for simplicity)
        locs = [wa.original_location for wa in was]
        for i in range(len(locs)):
            for j in range(i + 1, len(locs)):
                G.add_edge(locs[i], locs[j], weight=50.0)

        batches = form_congestion_aware_batches(
            wave_assignments=was,
            predictor=predictor,
            aisle_features=aisle_features,
            G=G,
            penalty_weight=0.5,
        )

        # No picks dropped
        all_ids = [wa_id for b in batches for wa_id in b.wave_assignment_ids]
        assert len(all_ids) == len(was), (
            f"Expected {len(was)} total picks across batches, got {len(all_ids)}"
        )

        # No duplicates
        assert len(all_ids) == len(set(all_ids)), (
            "Duplicate WaveAssignment IDs found across batches"
        )

        # All input IDs present
        assert set(all_ids) == {wa.id for wa in was}, (
            "Some WaveAssignment IDs are missing from batch output"
        )


# ─────────────────────────────────────────────────────────────────────────────
# TEST 4 — penalty_weight=0.0 behaves as pure savings (no ML bias)
# ─────────────────────────────────────────────────────────────────────────────

class TestPenaltyWeightZero:
    """
    With penalty_weight=0.0, form_congestion_aware_batches should behave
    as savings-only batching — predictor probabilities have no influence.
    """

    def test_penalty_weight_zero_equals_savings_only(self) -> None:
        """
        With penalty_weight=0.0, the congestion penalty term vanishes.

        The predictor can return any value — the output should match what
        pure savings (no penalty) would produce.  Specifically, with λ=0,
        adjusted_savings = cw_savings, and all profitable merges are accepted
        regardless of aisle congestion risk.

        Verification: call the function twice — once with predict_proba=0.9
        (very high risk) and once with predict_proba=0.0 (no risk).  With λ=0,
        both must produce batches with identical WA-set composition.
        """
        was = [
            StubWA(id=1, quantity_to_pick=5, original_location="A-01-001"),
            StubWA(id=2, quantity_to_pick=5, original_location="A-01-002"),
            StubWA(id=3, quantity_to_pick=5, original_location="B-01-001"),
        ]

        aisle_features = {
            "A-01": _make_aisle_features(historical_blocking_rate=0.9),
            "B-01": _make_aisle_features(historical_blocking_rate=0.9),
        }

        G = _build_minimal_graph()
        G.add_node("A-01-002", x=100.0, y=150.0)
        G.add_edge("A-01-001", "A-01-002", weight=50.0)
        G.add_edge("LC-01",    "A-01-002", weight=180.0)

        # Run with high-risk predictor but λ=0
        predictor_high = MagicMock()
        predictor_high.predict_proba.return_value = 0.9

        batches_high = form_congestion_aware_batches(
            wave_assignments=was,
            predictor=predictor_high,
            aisle_features=aisle_features,
            G=G,
            penalty_weight=0.0,       # ← zero penalty
        )

        # Run with zero-risk predictor and λ=0
        predictor_zero = MagicMock()
        predictor_zero.predict_proba.return_value = 0.0

        batches_zero = form_congestion_aware_batches(
            wave_assignments=was,
            predictor=predictor_zero,
            aisle_features=aisle_features,
            G=G,
            penalty_weight=0.0,
        )

        # Normalize batches to sets of WA-ID frozensets for comparison
        def _batch_signatures(batches: list[Batch]) -> set[frozenset]:
            return {frozenset(b.wave_assignment_ids) for b in batches}

        assert _batch_signatures(batches_high) == _batch_signatures(batches_zero), (
            "With penalty_weight=0.0, predictor probability should have no "
            "effect on batch composition, but results differ"
        )

        # Capacity still respected
        for b in batches_high:
            assert b.total_quantity <= TROLLEY_CAPACITY


# ─────────────────────────────────────────────────────────────────────────────
# TEST 5 — Static penalty: high-blocking picks seed separate batches
# ─────────────────────────────────────────────────────────────────────────────

class TestStaticPenaltyHighBlockingIsolation:
    """
    Condition (b): with penalty_weight=1.0 and two aisles (high vs. low blocking
    rate), high-blocking picks should be placed in separate batches from
    low-blocking picks rather than sharing a batch.
    """

    def test_static_penalty_avoids_high_blocking_aisles(self) -> None:
        """
        With λ=1.0, picks from a high-risk aisle (rate=0.9) should not be
        batched with picks from a low-risk aisle (rate=0.1) when capacity
        allows separate batches.

        Setup: 4 high-risk picks (A-01, rate=0.9) + 4 low-risk picks (B-01, rate=0.1).
        Each pick has quantity=3 so two picks of the same type fit in one batch (6≤27).
        With λ=1.0, the adjusted score for adding a high-risk aisle to a low-risk
        batch = 0 - 1.0 × 0.9 = -0.9 (rejected), while adding same-aisle picks
        = 1 - 0 = 1 (accepted).  This forces same-aisle grouping.
        """
        # 4 high-risk picks (A-01) + 4 low-risk picks (B-01)
        high_risk_was = [
            StubWA(id=i, quantity_to_pick=3, original_location=f"A-01-{i:03d}")
            for i in range(1, 5)
        ]
        low_risk_was = [
            StubWA(id=i, quantity_to_pick=3, original_location=f"B-01-{i:03d}")
            for i in range(5, 9)
        ]
        all_was = high_risk_was + low_risk_was

        aisle_features = {
            "A-01": _make_aisle_features(historical_blocking_rate=0.9),
            "B-01": _make_aisle_features(historical_blocking_rate=0.1),
        }

        batches = form_static_penalty_batches(
            wave_assignments=all_was,
            aisle_features=aisle_features,
            penalty_weight=1.0,     # ← maximum penalty
        )

        # Check that no batch mixes A-01 and B-01 picks
        high_ids = {wa.id for wa in high_risk_was}
        low_ids  = {wa.id for wa in low_risk_was}

        mixed_batches = 0
        for b in batches:
            wa_ids_in_batch = set(b.wave_assignment_ids)
            has_high = bool(wa_ids_in_batch & high_ids)
            has_low  = bool(wa_ids_in_batch & low_ids)
            if has_high and has_low:
                mixed_batches += 1

        assert mixed_batches == 0, (
            f"With penalty_weight=1.0, expected 0 mixed-aisle batches, "
            f"got {mixed_batches}.  High-blocking picks should seed separate batches."
        )

        # Coverage check
        all_out_ids = {wa_id for b in batches for wa_id in b.wave_assignment_ids}
        assert all_out_ids == {wa.id for wa in all_was}, "Some picks were dropped"

        # Capacity check
        for b in batches:
            assert b.total_quantity <= TROLLEY_CAPACITY


# ─────────────────────────────────────────────────────────────────────────────
# TEST 6 — Post-hoc penalty: aisle overlap ≤ FCFS aisle overlap
# ─────────────────────────────────────────────────────────────────────────────

class TestPosthocPenaltyReducesAisleOverlap:
    """
    Condition (c): after post-hoc swapping, the number of batches that share
    a high-probability aisle is ≤ that of the initial FCFS batches.
    """

    def test_posthoc_penalty_reduces_aisle_overlap(self) -> None:
        """
        Creates a scenario where FCFS assigns picks from a congested aisle (A-01)
        across multiple batches.  Post-hoc swapping should consolidate them,
        reducing the number of batches that share this high-risk aisle.

        Setup: 6 picks — 4 from A-01 (high risk) and 2 from B-01 (low risk).
        FCFS will interleave them: [A1,B1,A2], [B2,A3,A4] — two batches each
        visiting A-01 (high risk).

        Post-hoc with a predictor that returns 0.9 for A-01 and 0.1 for B-01
        should try to consolidate A-01 picks into fewer batches.

        Test asserts: aisle_overlap_posthoc ≤ aisle_overlap_fcfs
        (i.e., post-hoc does not make overlap worse than FCFS).
        """
        # Interleaved input: A-01 and B-01 picks alternating
        was = [
            StubWA(id=1, quantity_to_pick=4, original_location="A-01-001"),
            StubWA(id=2, quantity_to_pick=4, original_location="B-01-001"),
            StubWA(id=3, quantity_to_pick=4, original_location="A-01-002"),
            StubWA(id=4, quantity_to_pick=4, original_location="B-01-002"),
            StubWA(id=5, quantity_to_pick=4, original_location="A-01-003"),
            StubWA(id=6, quantity_to_pick=4, original_location="A-01-004"),
        ]
        # qty=4 × 6 picks = 24 total; TROLLEY_CAPACITY=27 so they could all fit in one batch
        # FCFS will split them because 4×6=24 < 27 (they might fit in one batch actually)
        # Let's use qty=7 each: 7×6=42 → needs at least 2 batches
        was = [
            StubWA(id=1, quantity_to_pick=7, original_location="A-01-001"),
            StubWA(id=2, quantity_to_pick=7, original_location="B-01-001"),
            StubWA(id=3, quantity_to_pick=7, original_location="A-01-002"),
            StubWA(id=4, quantity_to_pick=7, original_location="B-01-002"),
            StubWA(id=5, quantity_to_pick=7, original_location="A-01-003"),
            StubWA(id=6, quantity_to_pick=7, original_location="A-01-004"),
        ]
        # FCFS: [1,2,3] → A-01+B-01 in batch1; [4,5,6] → A-01+B-01 in batch2
        # Total items per batch = 21 (3×7), both ≤ 27

        aisle_features = {
            "A-01": _make_aisle_features(historical_blocking_rate=0.9),
            "B-01": _make_aisle_features(historical_blocking_rate=0.1),
        }

        def _mock_predict_proba(features_dict: dict) -> float:
            # High probability for A-01 aisles (historical_blocking_rate=0.9)
            rate = features_dict.get("historical_blocking_rate", 0.0)
            return 0.9 if rate >= 0.8 else 0.1

        predictor = MagicMock()
        predictor.predict_proba.side_effect = _mock_predict_proba

        # ── Compute FCFS aisle overlap ────────────────────────────────────────
        wa_aisle: dict[int, str] = {
            1: "A-01", 2: "B-01", 3: "A-01",
            4: "B-01", 5: "A-01", 6: "A-01",
        }

        def _count_high_risk_aisle_overlap(batches: list[Batch]) -> int:
            """Count batches that visit the high-risk aisle A-01."""
            return sum(
                1 for b in batches
                if any(wa_aisle.get(wid) == "A-01" for wid in b.wave_assignment_ids)
            )

        fcfs_batches   = form_fcfs_batches(was)
        overlap_before = _count_high_risk_aisle_overlap(fcfs_batches)

        posthoc_batches = form_posthoc_penalty_batches(
            wave_assignments=was,
            predictor=predictor,
            aisle_features=aisle_features,
        )
        overlap_after = _count_high_risk_aisle_overlap(posthoc_batches)

        assert overlap_after <= overlap_before, (
            f"Post-hoc penalty increased A-01 aisle overlap: "
            f"before={overlap_before}, after={overlap_after}"
        )

        # Coverage check
        all_out_ids = {wa_id for b in posthoc_batches for wa_id in b.wave_assignment_ids}
        assert all_out_ids == {wa.id for wa in was}, "Some picks were dropped by post-hoc"

        # Capacity check
        for b in posthoc_batches:
            assert b.total_quantity <= TROLLEY_CAPACITY, (
                f"Post-hoc batch exceeds TROLLEY_CAPACITY: {b.total_quantity}"
            )
