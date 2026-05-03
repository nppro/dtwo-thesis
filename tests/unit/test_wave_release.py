"""
Unit tests for simulation/wave_release.py — RQ4 adaptive wave-release strategies.

Covers:
  1. Arrival generators produce correct counts and timestamp ranges.
  2. Strategy functions fire correctly at specified conditions.
  3. Gini coefficient is numerically correct.
  4. run_shift_simulation() returns all required metric keys.

No DB required — all tests use synthetic graphs and sessions.
"""
from __future__ import annotations

import random

import pytest

from simulation.layout_generator import (
    LayoutConfig,
    build_synthetic_graph,
    make_synthetic_aisle_segment_map,
)
from simulation.wave_release import (
    FLASH_BURST_ORDERS,
    SHIFT_DURATION_S,
    STEADY_STATE_ORDERS,
    STRATEGIES,
    cliffs_delta,
    generate_order_arrivals,
    gini_coefficient,
    release_dt_adaptive,
    release_fixed_10min,
    run_shift_simulation,
)


# ── Shared fixture: small layout for fast simulation tests ────────────────────

@pytest.fixture(scope="module")
def small_layout():
    """Minimal 6-aisle layout for simulation tests."""
    cfg = LayoutConfig(n_aisles=6, n_cross_aisles=0, n_corridors=2)
    G   = build_synthetic_graph(cfg)
    asm = make_synthetic_aisle_segment_map(cfg)
    return cfg, G, asm


# ── Test 1 ─────────────────────────────────────────────────────────────────────

def test_steady_state_arrivals_count():
    """steady_state returns exactly STEADY_STATE_ORDERS timestamps all ≤ SHIFT_DURATION_S."""
    rng = random.Random(7)
    arrivals = generate_order_arrivals("steady_state", rng)

    assert len(arrivals) == STEADY_STATE_ORDERS, (
        f"Expected {STEADY_STATE_ORDERS} arrivals, got {len(arrivals)}"
    )
    assert all(t <= SHIFT_DURATION_S for t in arrivals), (
        f"Arrival exceeds SHIFT_DURATION_S: max={max(arrivals):.1f}s"
    )
    assert arrivals == sorted(arrivals), "Arrivals not sorted ascending"


# ── Test 2 ─────────────────────────────────────────────────────────────────────

def test_morning_peak_distribution():
    """70% ± 5% of morning_peak arrivals fall in [0, 7200s]."""
    rng = random.Random(13)
    arrivals = generate_order_arrivals("morning_peak", rng)

    assert len(arrivals) == 200, f"Expected 200 arrivals, got {len(arrivals)}"

    early_fraction = sum(1 for t in arrivals if t <= 7200.0) / len(arrivals)
    assert 0.65 <= early_fraction <= 0.75, (
        f"Early fraction {early_fraction:.2%} outside expected 65–75% range"
    )


# ── Test 3 ─────────────────────────────────────────────────────────────────────

def test_flash_burst_arrivals_window():
    """flash_burst: all arrivals in [0, 900s], count == FLASH_BURST_ORDERS."""
    rng = random.Random(21)
    arrivals = generate_order_arrivals("flash_burst", rng)

    assert len(arrivals) == FLASH_BURST_ORDERS, (
        f"Expected {FLASH_BURST_ORDERS} arrivals, got {len(arrivals)}"
    )
    assert all(t <= 900.0 for t in arrivals), (
        f"Flash-burst arrival beyond 900s: max={max(arrivals):.2f}s"
    )
    assert all(t >= 0.0 for t in arrivals), "Negative arrival timestamp"


# ── Test 4 ─────────────────────────────────────────────────────────────────────

def test_fixed_10min_triggers_at_interval():
    """release_fixed_10min fires at ≥600s elapsed, not before."""
    # elapsed = 601 - 0 = 601 ≥ 600 AND queue_size = 5 > 0 → True
    assert release_fixed_10min(
        current_time_s=601, queue_size=5, active_picker_count=0,
        last_release_time_s=0
    ) is True

    # elapsed = 599 < 600 → False
    assert release_fixed_10min(
        current_time_s=599, queue_size=5, active_picker_count=0,
        last_release_time_s=0
    ) is False

    # elapsed ≥ 600 but queue empty → False
    assert release_fixed_10min(
        current_time_s=601, queue_size=0, active_picker_count=0,
        last_release_time_s=0
    ) is False


# ── Test 5 ─────────────────────────────────────────────────────────────────────

def test_dt_adaptive_respects_picker_capacity():
    """release_dt_adaptive returns False when all pickers are busy (Gate 2)."""
    # active = 5 = n_pickers_total = 5 → Gate 2 blocks
    assert release_dt_adaptive(
        current_time_s=5000, queue_size=20, active_picker_count=5,
        last_release_time_s=0, n_pickers_total=5
    ) is False

    # active = 4 < n_pickers_total = 5 AND queue ≥ 5 AND elapsed ≥ 300 → True
    assert release_dt_adaptive(
        current_time_s=400, queue_size=20, active_picker_count=4,
        last_release_time_s=0, n_pickers_total=5
    ) is True

    # active = 0, but queue < MIN_QUEUE=5 → Gate 1 blocks
    assert release_dt_adaptive(
        current_time_s=400, queue_size=4, active_picker_count=0,
        last_release_time_s=0, n_pickers_total=5
    ) is False


# ── Test 6 ─────────────────────────────────────────────────────────────────────

def test_gini_coefficient_perfect_equality():
    """gini_coefficient([10, 10, 10, 10, 10]) == 0.0 (perfect equality)."""
    assert gini_coefficient([10, 10, 10, 10, 10]) == 0.0

    # All-zero workloads → 0.0 (no picks)
    assert gini_coefficient([0, 0, 0, 0, 0]) == 0.0

    # Single picker → 0.0 (no inequality possible)
    assert gini_coefficient([42.0]) == 0.0

    # Skewed is more unequal than uniform
    assert gini_coefficient([1, 1, 1, 1, 100]) > gini_coefficient([1, 2, 3, 4, 5])

    # Bounds: always in [0, 1]
    g = gini_coefficient([1, 0, 0, 0, 0])
    assert 0.0 <= g <= 1.0, f"Gini out of [0,1]: {g}"


# ── Test 7 ─────────────────────────────────────────────────────────────────────

def test_shift_simulation_returns_expected_keys(small_layout):
    """run_shift_simulation() returns dict with 7 required keys and n_waves_released ≥ 1."""
    cfg, G, asm = small_layout

    rng = random.Random(42)
    # Use a small arrivals list to keep test fast
    arrivals = [float(i * 200) for i in range(1, 11)]   # 10 arrivals, 200s apart

    result = run_shift_simulation(
        strategy_fn=STRATEGIES["dt_adaptive"],
        arrivals=arrivals,
        G=G,
        layout=cfg,
        aisle_seg_map=asm,
        rng=rng,
        n_pickers=5,
    )

    required_keys = {
        "gini_coefficient",
        "session_completion_time_s",
        "mean_wave_fulfillment_s",
        "labor_utilization",
        "n_waves_released",
        "throughput_lines_per_min",
        "total_picks",
    }
    assert required_keys.issubset(result.keys()), (
        f"Missing keys: {required_keys - set(result.keys())}"
    )

    assert result["n_waves_released"] >= 1, (
        f"Expected ≥1 wave released, got {result['n_waves_released']}"
    )
    assert 0.0 <= result["gini_coefficient"] <= 1.0, (
        f"Gini out of [0,1]: {result['gini_coefficient']}"
    )
    assert result["total_picks"] >= 1, "Expected ≥1 total pick"
