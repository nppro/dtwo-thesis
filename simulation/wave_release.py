"""
DTWO Wave Release Strategies
==============================
Models wave release strategies used in RQ4 experiments.

S06 implements the two fixed-interval baselines:
  - fixed_10min  : release one wave every 10 minutes
  - fixed_20min  : release one wave every 20 minutes

Deferred to later sessions:
  - threshold-adaptive : queue-depth trigger (S12)
  - DT-adaptive        : digital-twin state-informed (S14)

For RQ1–RQ3 experiments, all assignments for a given wave are
released at time 0 (single-wave mode — pass interval_minutes=0
or call get_wave_batches_fixed with all assignments in one group).

Usage (RQ4 baseline):
    batches = get_wave_batches_fixed(
        all_wave_assignments=assignments,
        interval_minutes=10.0,
    )
    for release_time_s, wave_batch in batches:
        # schedule SimPy process to start at release_time_s
        ...
"""
from __future__ import annotations

import enum
import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from db.models import WaveAssignment

logger = logging.getLogger("dtwo.simulation.wave_release")


# ──────────────────────────────────────────────────────────────────────────────
# WaveReleaseStrategy — strategy identifiers
# ──────────────────────────────────────────────────────────────────────────────

class WaveReleaseStrategy(str, enum.Enum):
    """
    Enumeration of supported wave release strategies.

    FIXED_10MIN and FIXED_20MIN are fully implemented in S06.
    ADAPTIVE is a placeholder — not implemented in S06.
    """
    FIXED_10MIN = "fixed_10min"
    FIXED_20MIN = "fixed_20min"
    ADAPTIVE    = "adaptive"    # placeholder — implemented in S12/S14


# ──────────────────────────────────────────────────────────────────────────────
# WAVE_RELEASE_INTERVALS — fixed-interval lookup table (minutes)
# ──────────────────────────────────────────────────────────────────────────────

WAVE_RELEASE_INTERVALS: dict[str, float] = {
    WaveReleaseStrategy.FIXED_10MIN: 10.0,
    WaveReleaseStrategy.FIXED_20MIN: 20.0,
}


# ──────────────────────────────────────────────────────────────────────────────
# get_wave_batches_fixed — fixed-interval wave release
# ──────────────────────────────────────────────────────────────────────────────

def get_wave_batches_fixed(
    all_wave_assignments: list["WaveAssignment"],
    interval_minutes: float,
    sim_start_time_s: float = 0.0,
) -> list[tuple[float, list["WaveAssignment"]]]:
    """
    Split wave assignments into batches released at fixed intervals.

    Wave assignments are grouped by their wave_id (each unique wave_id = one
    release). Releases are spaced by `interval_minutes × 60` seconds,
    starting at `sim_start_time_s`.

    This implements the RQ4 Fixed-10min and Fixed-20min baselines.
    For RQ1–RQ3 experiments (single-wave mode), pass all assignments
    for one wave and interval_minutes=0 to get a single release at time 0.

    Parameters
    ----------
    all_wave_assignments : list[WaveAssignment]
        Wave assignments to schedule. Grouped by `wa.wave_id`.
    interval_minutes : float
        Time between consecutive wave releases in minutes (10.0 or 20.0).
    sim_start_time_s : float
        Simulation clock time (seconds) at which the first wave is released.
        Default: 0.0 (start of simulation).

    Returns
    -------
    list[tuple[float, list[WaveAssignment]]]
        Sorted list of (release_time_s, assignments) tuples.
        One tuple per unique wave_id encountered in input.
        Release times are: sim_start_time_s + i × interval_minutes × 60.

    Notes
    -----
    - Wave groups are ordered by their first occurrence in `all_wave_assignments`
      (preserves natural dataset order).
    - If `interval_minutes == 0`, all waves are released at `sim_start_time_s`
      (single-wave mode for RQ1–RQ3).
    """
    if not all_wave_assignments:
        logger.warning("get_wave_batches_fixed called with empty assignment list")
        return []

    # Group assignments by wave_id, preserving insertion order
    wave_groups: dict[int, list["WaveAssignment"]] = {}
    for wa in all_wave_assignments:
        wave_id = wa.wave_id
        if wave_id not in wave_groups:
            wave_groups[wave_id] = []
        wave_groups[wave_id].append(wa)

    interval_s = interval_minutes * 60.0

    result: list[tuple[float, list["WaveAssignment"]]] = []
    for i, (wave_id, assignments) in enumerate(wave_groups.items()):
        release_time_s = sim_start_time_s + i * interval_s
        result.append((release_time_s, assignments))
        logger.debug(
            f"Wave {wave_id}: {len(assignments)} assignments "
            f"→ release at t={release_time_s:.1f}s"
        )

    logger.info(
        f"get_wave_batches_fixed: {len(result)} wave releases scheduled "
        f"(interval={interval_minutes} min, start={sim_start_time_s}s)"
    )
    return result
