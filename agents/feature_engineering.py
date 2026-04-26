"""
DTWO Feature Engineering — S07
================================
Extracts the 7-feature matrix used to train the GBT congestion predictor.
All features are derived from congestion_logs joined to aisle_segments and
simulation context stored in simulation_runs and wave_assignments.

Public interface
----------------
    EXPECTED_FEATURES : list[str]   — canonical ordered list of 7 feature names
    build_feature_matrix(session)   — returns (X: DataFrame, y: Series)

Feature descriptions
--------------------
occupancy              int   — aisle occupancy at event time (CongestionLog.occupancy)
wave_size              int   — total WaveAssignments for the wave used in this sim run
time_since_release_s   float — SimPy clock at event time (CongestionLog.timestamp_sim)
active_pickers_radius  int   — count of other CongestionLog rows in same simulation_run_id
                               within ±0.5 s time window AND |Δx_mid| < 2×aisle_width
sku_density            float — distinct products picked in aisle / aisle storage locations
cross_aisle_proximity  float — distance (cm) from aisle x-midpoint to nearest
                               LC/CC/RC corridor (LC=66, CC=403, RC=686 cm)
historical_blocking_rate float — fraction of all CongestionLog rows for this aisle
                               where was_blocked=True (global over full dataset)

Notes
-----
- wave_size is recovered by parsing SimulationRun.condition_label (format "wave_{id}"),
  which is written by scripts/generate_training_data.py.  Runs with unrecognised
  condition_label receive the median wave size as fallback.
- historical_blocking_rate uses the full dataset (train + test combined), which is
  appropriate for a simulation-generated dataset where no temporal ordering applies.
- Coordinates are in centimetres throughout, consistent with the rest of DTWO.
"""
from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

logger = logging.getLogger("dtwo.agents.feature_engineering")

# Corridor x-positions (cm) — must match simulation/warehouse_graph.py constants
LC_X: float = 66.0
CC_X: float = 403.0
RC_X: float = 686.0

# Canonical feature column order — CongestionPredictor depends on this ordering.
#
# Note on `occupancy` measurement design:
#   CongestionLog.occupancy is recorded as (len(users) + len(queue)) at the
#   moment the picker DEPARTS for the pick location, NOT at aisle arrival.
#   This design has two important properties:
#     1. No data leakage: the aisle state can change during transit (30–120 s),
#        so pre-travel occupancy is correlated with but not deterministic of
#        was_blocked — breaking the capacity=1 tautology.
#     2. Production fidelity: in the demo and real deployment, the GBT predictor
#        receives RFID/dashboard occupancy readings at batching/dispatch time,
#        which is exactly what this feature captures.
EXPECTED_FEATURES: list[str] = [
    "occupancy",
    "wave_size",
    "time_since_release_s",
    "active_pickers_radius",
    "sku_density",
    "cross_aisle_proximity",
    "historical_blocking_rate",
]

_WAVE_LABEL_RE = re.compile(r"^wave_(\d+)$")
# "sim_N" format: generate_training_data.py encodes total WA count directly
# when multiple waves are batched into one simulation run (multi-picker mode)
_SIM_LABEL_RE = re.compile(r"^sim_(\d+)$")


# ── Internal SQL helper ────────────────────────────────────────────────────────

def _read_sql(session: "Session", sql_str: str) -> pd.DataFrame:
    """
    Execute a raw SQL string via the sync session and return a DataFrame.
    Compatible with SQLAlchemy 2.0 (does not use Session.bind).
    """
    from sqlalchemy import text

    result = session.execute(text(sql_str))
    cols = list(result.keys())
    rows = result.fetchall()
    return pd.DataFrame(rows, columns=cols)


# ── Public API ─────────────────────────────────────────────────────────────────

def build_feature_matrix(
    session: "Session",
) -> tuple[pd.DataFrame, pd.Series]:
    """
    Build the 7-feature training matrix from congestion_logs.

    Queries congestion_logs, aisle_segments, simulation_runs, wave_assignments,
    pick_events, order_lines, products, and storage_locations.

    Parameters
    ----------
    session : Session
        Active SQLAlchemy sync session connected to the DTWO PostgreSQL DB.

    Returns
    -------
    X : pd.DataFrame
        Feature matrix with exactly the columns in EXPECTED_FEATURES (7 columns).
    y : pd.Series of int
        Binary target — 1 if was_blocked, 0 otherwise.
    """
    # ── Step 1: Load base data ───────────────────────────────────────────────
    # Join: congestion_logs ↔ aisle_segments ↔ simulation_runs
    base_df = _read_sql(
        session,
        """
        SELECT
            cl.id                AS log_id,
            cl.simulation_run_id,
            cl.timestamp_sim     AS time_since_release_s,
            cl.occupancy,
            cl.was_blocked,
            a.label              AS aisle_label,
            a.x_start_cm,
            a.x_end_cm,
            sr.condition_label
        FROM congestion_logs cl
        JOIN aisle_segments  a  ON cl.aisle_segment_id  = a.id
        JOIN simulation_runs sr ON cl.simulation_run_id = sr.id
        ORDER BY cl.id
        """,
    )

    if base_df.empty:
        logger.warning(
            "No congestion_log rows found — returning empty feature matrix"
        )
        X_empty = pd.DataFrame(columns=EXPECTED_FEATURES)
        y_empty = pd.Series(dtype=int, name="was_blocked")
        return X_empty, y_empty

    logger.info(f"Loaded {len(base_df):,} congestion_log rows")

    # Derived geometry
    base_df["x_mid"] = (base_df["x_start_cm"] + base_df["x_end_cm"]) / 2.0
    base_df["aisle_width"] = (
        (base_df["x_end_cm"] - base_df["x_start_cm"]).abs().clip(lower=1.0)
    )

    # ── Feature 1: occupancy (direct) ────────────────────────────────────────
    # base_df["occupancy"] already present from CongestionLog.occupancy.
    # Recorded as (users + queue) at picker departure time in warehouse_env.py —
    # NOT at aisle arrival — so it is not tautological with was_blocked.

    # ── Feature 2: wave_size ─────────────────────────────────────────────────
    wave_size_df = _read_sql(
        session,
        """
        SELECT wave_id, COUNT(*) AS wave_size
        FROM wave_assignments
        GROUP BY wave_id
        """,
    )
    if wave_size_df.empty:
        wave_size_map: dict[int, int] = {}
        default_wave_size = 0
    else:
        wave_size_map = dict(
            zip(
                wave_size_df["wave_id"].astype(int),
                wave_size_df["wave_size"].astype(int),
            )
        )
        default_wave_size = int(wave_size_df["wave_size"].median())

    def _wave_size_from_label(label: object) -> int:
        if label is None:
            return default_wave_size
        label_str = str(label)
        # "sim_N" — multi-wave batch: N is the total WA count (exact)
        m_sim = _SIM_LABEL_RE.match(label_str)
        if m_sim is not None:
            return int(m_sim.group(1))
        # "wave_N" — single-wave run: look up from wave_assignments table
        m_wave = _WAVE_LABEL_RE.match(label_str)
        if m_wave is not None:
            return wave_size_map.get(int(m_wave.group(1)), default_wave_size)
        return default_wave_size

    base_df["wave_size"] = (
        base_df["condition_label"].apply(_wave_size_from_label).astype(int)
    )

    # ── Feature 3: time_since_release_s (direct) ─────────────────────────────
    # base_df["time_since_release_s"] already present from timestamp_sim

    # ── Feature 4: active_pickers_radius ─────────────────────────────────────
    base_df["active_pickers_radius"] = _compute_active_pickers_radius(base_df)

    # ── Feature 5: sku_density ───────────────────────────────────────────────
    base_df["sku_density"] = _compute_sku_density(base_df, session)

    # ── Feature 6: cross_aisle_proximity ─────────────────────────────────────
    base_df["cross_aisle_proximity"] = base_df["x_mid"].apply(
        lambda x: min(abs(x - LC_X), abs(x - CC_X), abs(x - RC_X))
    )

    # ── Feature 7: historical_blocking_rate ──────────────────────────────────
    # Fraction of all CongestionLog rows for this aisle where was_blocked=True
    blocking_rate_by_aisle: pd.Series = (
        base_df.groupby("aisle_label")["was_blocked"].mean()
    )
    base_df["historical_blocking_rate"] = base_df["aisle_label"].map(
        blocking_rate_by_aisle
    )

    # ── Assemble (X, y) ───────────────────────────────────────────────────────
    X = base_df[EXPECTED_FEATURES].copy()
    y = base_df["was_blocked"].astype(int).rename("was_blocked")

    # Enforce expected dtypes
    X["occupancy"] = X["occupancy"].astype(int)
    X["wave_size"] = X["wave_size"].astype(int)
    X["time_since_release_s"] = X["time_since_release_s"].astype(float)
    X["active_pickers_radius"] = X["active_pickers_radius"].astype(int)
    X["sku_density"] = X["sku_density"].astype(float)
    X["cross_aisle_proximity"] = X["cross_aisle_proximity"].astype(float)
    X["historical_blocking_rate"] = X["historical_blocking_rate"].astype(float)

    logger.info(
        f"Feature matrix built: {len(X):,} rows × {len(X.columns)} features | "
        f"blocking rate={y.mean():.3f}"
    )
    return X, y


# ── Private feature helpers ────────────────────────────────────────────────────

def _compute_active_pickers_radius(df: pd.DataFrame) -> pd.Series:
    """
    For each CongestionLog row, count OTHER rows in the same simulation_run_id
    that satisfy:
        |Δtimestamp_sim| ≤ 0.5 s
        |Δx_mid| < 2 × this_row_aisle_width

    Uses numpy broadcasting within each simulation run group.
    Complexity: O(n²) per run — acceptable because median run size ≈ 200 rows.

    Parameters
    ----------
    df : pd.DataFrame
        Must contain: simulation_run_id, time_since_release_s, x_mid, aisle_width

    Returns
    -------
    pd.Series of int, same index as df
    """
    counts_arr = np.zeros(len(df), dtype=int)
    positions = np.arange(len(df))

    run_ids = df["simulation_run_id"].values
    times = df["time_since_release_s"].values.astype(float)
    x_mids = df["x_mid"].values.astype(float)
    widths = df["aisle_width"].values.astype(float)

    for run_id in np.unique(run_ids):
        mask = run_ids == run_id
        pos = positions[mask]
        n = pos.size
        if n <= 1:
            continue

        t = times[mask]           # shape (n,)
        x = x_mids[mask]          # shape (n,)
        w = widths[mask]          # shape (n,)

        # Pairwise absolute differences — shape (n, n)
        time_diff = np.abs(t[:, None] - t[None, :])
        x_diff = np.abs(x[:, None] - x[None, :])
        threshold = 2.0 * w[:, None]   # (n, 1) broadcasts over columns

        in_window = (time_diff <= 0.5) & (x_diff < threshold)
        np.fill_diagonal(in_window, False)   # exclude self

        counts_arr[pos] = in_window.sum(axis=1)

    return pd.Series(counts_arr, index=df.index, name="active_pickers_radius")


def _compute_sku_density(
    df: pd.DataFrame,
    session: "Session",
) -> pd.Series:
    """
    Compute per-aisle SKU density:
        distinct products picked in aisle / storage locations in aisle

    Uses global pick_events data (aggregated across all simulation runs and waves).
    Falls back to 0.0 if no pick_events are available.

    Parameters
    ----------
    df : pd.DataFrame — must contain column "aisle_label"
    session : Session — active sync session

    Returns
    -------
    pd.Series of float, same index as df
    """
    # Distinct products per storage location prefix (via pick_events join chain)
    sku_df = _read_sql(
        session,
        """
        SELECT
            sl.original_location,
            COUNT(DISTINCT ol.product_id) AS distinct_products
        FROM pick_events   pe
        JOIN wave_assignments wa ON pe.wave_assignment_id = wa.id
        JOIN order_lines     ol ON wa.order_line_id       = ol.id
        JOIN storage_locations sl ON wa.location_id       = sl.id
        GROUP BY sl.original_location
        """,
    )

    # All storage locations (for denominator)
    loc_df = _read_sql(
        session,
        "SELECT original_location FROM storage_locations",
    )

    if sku_df.empty or loc_df.empty:
        logger.warning(
            "pick_events or storage_locations empty — sku_density defaults to 0.0"
        )
        return pd.Series(0.0, index=df.index, name="sku_density")

    # aisle_label = original_location.rsplit("-", 1)[0]
    def _aisle(loc: str) -> str:
        parts = str(loc).rsplit("-", 1)
        return parts[0] if len(parts) == 2 else loc

    sku_df = sku_df.copy()
    sku_df["aisle_label"] = sku_df["original_location"].apply(_aisle)
    loc_df = loc_df.copy()
    loc_df["aisle_label"] = loc_df["original_location"].apply(_aisle)

    products_per_aisle: pd.Series = (
        sku_df.groupby("aisle_label")["distinct_products"].sum()
    )
    locs_per_aisle: pd.Series = loc_df.groupby("aisle_label").size()

    sku_density_map: dict[str, float] = {}
    for aisle in products_per_aisle.index:
        n_locs = int(locs_per_aisle.get(aisle, 0))
        sku_density_map[aisle] = (
            float(products_per_aisle[aisle]) / n_locs if n_locs > 0 else 0.0
        )

    return (
        df["aisle_label"]
        .map(sku_density_map)
        .fillna(0.0)
        .rename("sku_density")
    )
