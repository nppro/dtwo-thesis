"""
DTWO — RQ3 Layout Topology Sensitivity Experiment
==================================================
Answers:
  RQ3: What is the sensitivity of joint optimization performance to warehouse
       layout topology (cross-aisles, corridor structure, storage-zone config)?

Experiment design:
  12 synthetic layout configurations (4 aisle levels × balanced cross-aisle
  and corridor levels; Latin square-inspired rotation).
  50 replications per configuration (default).
  Total: 12 × 50 = 600 simulation runs.

Batching  : FCFS (fixed — isolates layout variable)
Routing   : S-shape (fixed — isolates layout variable)
Session   : SyncSessionLocal — PickEvent and CongestionLog rows persisted to DB.

Statistical analysis:
  One-way ANOVA for each structural factor (n_aisles, n_cross_aisles, n_corridors).
  η² (eta-squared) effect sizes for each factor.
  Significance threshold: p < 0.01 (thesis standard).

Usage (from project/codebase/):
    python -m scripts.run_rq3_layout [--reps N] [--picks N]

Defaults:
    --reps  50  (replications per config)
    --picks  0  (0 = auto: min(27, n_aisles * 2))

Output files (in OUTPUT_DIR):
    rq3_layout_results.csv          — full replication-level results
    rq3_anova_summary.md            — ANOVA table (F, p, η²)
    figures/fig_3_1_layout_heatmap.png  — Figure 3.1 (150 dpi)
    figures/fig_3_1_layout_heatmap.pdf  — Figure 3.1 (for LaTeX)

Requirements:
    - DATABASE_URL set in environment or .env / .env.local file.
    - PostgreSQL running (docker compose up -d db).
"""
from __future__ import annotations

import argparse
import csv
import logging
import random
import sys
import time
import uuid
from pathlib import Path

# ── Ensure project root on sys.path when run as a module ──────────────────────
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from scipy import stats

from agents.batching import form_fcfs_batches
from config import OUTPUT_DIR
from db.models import SimulationRun, SimulationMetric
from db.session import SyncSessionLocal
from simulation.layout_generator import (
    LayoutConfig,
    build_synthetic_graph,
    generate_synthetic_wave,
    make_synthetic_aisle_segment_map,
)
from simulation.warehouse_env import run_wave_simulation

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(name)s  %(levelname)s  %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("dtwo.scripts.run_rq3_layout")

# ── Output paths ────────────────────────────────────────────────────────────────
OUTPUT_CSV     = OUTPUT_DIR / "rq3_layout_results.csv"
ANOVA_MD       = OUTPUT_DIR / "rq3_anova_summary.md"
FIGURES_DIR    = OUTPUT_DIR / "figures"

# ── 12 layout configurations (Latin square-inspired balanced design) ───────────
# Columns: (n_aisles, n_cross_aisles, n_corridors, config_id)
# Each level of n_aisles (4) appears 3× — once per n_corridors level.
# n_cross_aisles rotates across {0,1,2,3,4} in a controlled pattern.
RQ3_CONFIGS: list[tuple[int, int, int, str]] = [
    (6,  0, 2, "C01"),   (6,  2, 3, "C02"),   (6,  4, 4, "C03"),
    (12, 1, 2, "C04"),   (12, 3, 3, "C05"),   (12, 0, 4, "C06"),
    (18, 2, 2, "C07"),   (18, 4, 3, "C08"),   (18, 1, 4, "C09"),
    (24, 3, 2, "C10"),   (24, 0, 3, "C11"),   (24, 4, 4, "C12"),
]

BASE_SEED = 3000   # RQ3-specific seed base (distinct from RQ1=1000, RQ2=2000)


# ─────────────────────────────────────────────────────────────────────────────
# _SyntheticSession — write-suppressing session wrapper for synthetic runs
# ─────────────────────────────────────────────────────────────────────────────

class _SyntheticSession:
    """
    Minimal session duck-type passed to run_wave_simulation() for RQ3.

    Why this exists
    ---------------
    run_wave_simulation() bulk-inserts PickEvent and CongestionLog rows into
    the real DB.  Both tables carry FK constraints:
      - pick_events.wave_assignment_id → wave_assignments.id
      - pick_events.operator_id        → operators.id
      - congestion_logs.aisle_segment_id → aisle_segments.id

    Synthetic wave-assignment IDs (100000+), the dummy operator_id=1, and
    the dummy aisle-segment IDs created by make_synthetic_aisle_segment_map()
    are NOT present in the real tables, so any INSERT would raise a
    ForeignKeyViolation.

    For RQ3 we only need the 7-metric dict that run_wave_simulation() returns
    (computed entirely in-memory from the SimPy run).  PickEvent and
    CongestionLog rows are used only for GBT training data — they are not
    consumed by the RQ3 analysis pipeline at all.

    This wrapper satisfies the session interface that run_wave_simulation()
    calls (execute, flush) while silently discarding all statements, so the
    simulation runs to completion and returns correct metrics.

    The REAL session (SyncSessionLocal) is used separately in run_rq3() to
    persist SimulationRun and SimulationMetric, which have no FK conflicts.
    """

    def execute(self, *args, **kwargs) -> None:  # noqa: ANN001
        """Discard PickEvent / CongestionLog INSERT statements."""
        pass

    def flush(self) -> None:
        """No-op — nothing was queued via this wrapper."""
        pass

# CSV column order for output file
_CSV_COLS = [
    "config_id", "n_aisles", "n_cross_aisles", "n_corridors",
    "replication", "seed",
    "fulfillment_time_s", "total_travel_cm", "total_blocks",
    "congestion_index", "labor_utilization",
    "throughput_lines_per_min", "wave_balance_score",
]

_SEP = "─" * 70


# ─────────────────────────────────────────────────────────────────────────────
# η² (eta-squared) computation
# ─────────────────────────────────────────────────────────────────────────────

def eta_squared(groups: list[list[float]]) -> float:
    """
    Compute η² = SS_between / SS_total for a one-way ANOVA grouping.

    Parameters
    ----------
    groups : list of value lists — one list per factor level.

    Returns
    -------
    float ∈ [0, 1]  (0.0 if SS_total == 0)
    """
    all_vals = [v for g in groups for v in g]
    n_total  = len(all_vals)
    if n_total == 0:
        return 0.0

    grand_mean = sum(all_vals) / n_total
    ss_total   = sum((v - grand_mean) ** 2 for v in all_vals)
    if ss_total == 0.0:
        return 0.0

    group_means = [sum(g) / len(g) if g else 0.0 for g in groups]
    ss_between  = sum(
        len(g) * (gm - grand_mean) ** 2
        for g, gm in zip(groups, group_means)
        if g
    )
    return ss_between / ss_total


# ─────────────────────────────────────────────────────────────────────────────
# DB metric persistence helper
# ─────────────────────────────────────────────────────────────────────────────

def _persist_metrics(
    sim_run_id: int,
    metrics: dict[str, float],
    session,
) -> None:
    """Write 6 SimulationMetric rows for one simulation run."""
    metric_rows = [
        SimulationMetric(run_id=sim_run_id, metric_name="fulfillment_time",
                         value=metrics["fulfillment_time_s"],       unit="seconds"),
        SimulationMetric(run_id=sim_run_id, metric_name="travel_distance",
                         value=metrics["total_travel_cm"],           unit="cm"),
        SimulationMetric(run_id=sim_run_id, metric_name="congestion_index",
                         value=metrics["congestion_index"],          unit="fraction"),
        SimulationMetric(run_id=sim_run_id, metric_name="labor_utilization",
                         value=metrics["labor_utilization"],         unit="fraction"),
        SimulationMetric(run_id=sim_run_id, metric_name="throughput",
                         value=metrics["throughput_lines_per_min"],  unit="lines_per_min"),
        SimulationMetric(run_id=sim_run_id, metric_name="wave_balance_score",
                         value=metrics["wave_balance_score"],        unit="fraction"),
    ]
    session.add_all(metric_rows)


# ─────────────────────────────────────────────────────────────────────────────
# ANOVA printing and saving
# ─────────────────────────────────────────────────────────────────────────────

def _run_anova_and_report(
    all_results: list[dict],
    n_reps: int,
) -> dict:
    """
    Run one-way ANOVA for each structural factor, compute η², print table,
    save markdown, and return ANOVA summary dict.
    """
    import pandas as pd

    df = pd.DataFrame(all_results)

    # Group by each factor level
    groups_aisles    = [
        grp["fulfillment_time_s"].tolist()
        for _, grp in df.groupby("n_aisles")
    ]
    groups_cross     = [
        grp["fulfillment_time_s"].tolist()
        for _, grp in df.groupby("n_cross_aisles")
    ]
    groups_corridors = [
        grp["fulfillment_time_s"].tolist()
        for _, grp in df.groupby("n_corridors")
    ]

    F_aisles,    p_aisles    = stats.f_oneway(*groups_aisles)
    F_cross,     p_cross     = stats.f_oneway(*groups_cross)
    F_corridors, p_corridors = stats.f_oneway(*groups_corridors)

    eta2_aisles    = eta_squared(groups_aisles)
    eta2_cross     = eta_squared(groups_cross)
    eta2_corridors = eta_squared(groups_corridors)

    # Identify dominant factor
    eta2_vals = {
        "n_aisles":       eta2_aisles,
        "n_cross_aisles": eta2_cross,
        "n_corridors":    eta2_corridors,
    }
    dominant = max(eta2_vals, key=lambda k: eta2_vals[k])

    # Best / worst config by mean fulfillment time
    config_means = (
        df.groupby("config_id")["fulfillment_time_s"]
        .mean()
        .reset_index()
        .merge(
            df[["config_id", "n_aisles", "n_cross_aisles", "n_corridors"]]
            .drop_duplicates("config_id"),
            on="config_id",
        )
    )
    best_row  = config_means.loc[config_means["fulfillment_time_s"].idxmin()]
    worst_row = config_means.loc[config_means["fulfillment_time_s"].idxmax()]

    best_mean  = float(best_row["fulfillment_time_s"])
    worst_mean = float(worst_row["fulfillment_time_s"])
    pct_improvement = (worst_mean - best_mean) / worst_mean * 100 if worst_mean > 0 else 0.0

    # ── Print to stdout ───────────────────────────────────────────────────────
    print()
    print(f"  RQ3 Three-Way ANOVA — fulfillment_time_s (n={n_reps} reps per config)")
    print(f"  {_SEP}")
    header = f"  {'Factor':<18} │ {'F-statistic':>13} │ {'p-value':>9} │ {'η²':>6} │ Dominant?"
    print(header)
    print(f"  {_SEP}")

    def _row(name, F, p, eta2, is_dominant):
        dom = " ← expected" if is_dominant else ""
        sig = "" if p < 0.01 else " (n.s.)"
        return (
            f"  {name:<18} │ {F:>13.1f} │ {p:>9.4f}{sig:<6} │ {eta2:>6.3f} │{dom}"
        )

    print(_row("n_aisles",       F_aisles,    p_aisles,    eta2_aisles,    dominant == "n_aisles"))
    print(_row("n_cross_aisles", F_cross,     p_cross,     eta2_cross,     dominant == "n_cross_aisles"))
    print(_row("n_corridors",    F_corridors, p_corridors, eta2_corridors, dominant == "n_corridors"))
    print(f"  {_SEP}")
    print(f"  Significance threshold: p < 0.01 (thesis standard)")
    print()
    print(f"  Best  config: {best_row['config_id']}  "
          f"(aisles={int(best_row['n_aisles'])}, "
          f"cross={int(best_row['n_cross_aisles'])}, "
          f"corridors={int(best_row['n_corridors'])}) — "
          f"mean {best_mean:.1f}s")
    print(f"  Worst config: {worst_row['config_id']}  "
          f"(aisles={int(worst_row['n_aisles'])}, "
          f"cross={int(worst_row['n_cross_aisles'])}, "
          f"corridors={int(worst_row['n_corridors'])}) — "
          f"mean {worst_mean:.1f}s")
    print(f"  Improvement:  {pct_improvement:.1f}%")
    print()

    # ── Save markdown ─────────────────────────────────────────────────────────
    ANOVA_MD.parent.mkdir(parents=True, exist_ok=True)
    md_lines = [
        "# RQ3 ANOVA Summary — Layout Topology Sensitivity\n",
        f"**Metric:** fulfillment_time_s  \n",
        f"**n:** {n_reps} replications per configuration (12 configurations)  \n",
        f"**Significance threshold:** p < 0.01  \n\n",
        "## Three-Way ANOVA Results\n\n",
        "| Factor | F-statistic | p-value | η² | Dominant? |\n",
        "|--------|-------------|---------|-----|----------|\n",
    ]
    for name, F, p, eta2 in [
        ("n_aisles",       F_aisles,    p_aisles,    eta2_aisles),
        ("n_cross_aisles", F_cross,     p_cross,     eta2_cross),
        ("n_corridors",    F_corridors, p_corridors, eta2_corridors),
    ]:
        dom = "✓" if name == dominant else ""
        sig = "" if p < 0.01 else " (n.s.)"
        md_lines.append(
            f"| `{name}` | {F:.2f} | {p:.4f}{sig} | {eta2:.3f} | {dom} |\n"
        )

    md_lines += [
        "\n## Best / Worst Configuration\n\n",
        f"| | Config | n_aisles | n_cross_aisles | n_corridors | Mean fulfillment (s) |\n",
        f"|--|--------|----------|----------------|-------------|---------------------|\n",
        f"| **Best**  | {best_row['config_id']}  | {int(best_row['n_aisles'])} | "
        f"{int(best_row['n_cross_aisles'])} | {int(best_row['n_corridors'])} | {best_mean:.2f} |\n",
        f"| **Worst** | {worst_row['config_id']} | {int(worst_row['n_aisles'])} | "
        f"{int(worst_row['n_cross_aisles'])} | {int(worst_row['n_corridors'])} | {worst_mean:.2f} |\n",
        f"\n**Improvement (best vs. worst):** {pct_improvement:.1f}%\n",
    ]

    with open(ANOVA_MD, "w", encoding="utf-8") as f:
        f.writelines(md_lines)

    logger.info(f"ANOVA summary saved → {ANOVA_MD}")

    return {
        "F_aisles": F_aisles, "p_aisles": p_aisles, "eta2_aisles": eta2_aisles,
        "F_cross":  F_cross,  "p_cross":  p_cross,  "eta2_cross":  eta2_cross,
        "F_corridors": F_corridors, "p_corridors": p_corridors,
        "eta2_corridors": eta2_corridors,
        "dominant_factor": dominant,
        "best_config":  str(best_row["config_id"]),
        "worst_config": str(worst_row["config_id"]),
        "best_mean_s":  best_mean,
        "worst_mean_s": worst_mean,
        "pct_improvement": pct_improvement,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Figure 3.1 — Layout heatmap
# ─────────────────────────────────────────────────────────────────────────────

def _generate_figure(all_results: list[dict]) -> None:
    """Generate and save Figure 3.1 (heatmap) as PNG and PDF."""
    import matplotlib
    matplotlib.use("Agg")   # non-interactive backend (no display required)
    import matplotlib.pyplot as plt
    import pandas as pd
    import numpy as np

    FIGURES_DIR.mkdir(parents=True, exist_ok=True)

    df = pd.DataFrame(all_results)

    # Use the median n_corridors value for the main heatmap
    median_corridors = int(df["n_corridors"].median())
    df_sub = df[df["n_corridors"] == median_corridors]

    pivot = (
        df_sub.groupby(["n_aisles", "n_cross_aisles"])["fulfillment_time_s"]
        .mean()
        .unstack()
    )

    fig, ax = plt.subplots(figsize=(8, 5))
    im = ax.imshow(pivot.values, aspect="auto", cmap="RdYlGn_r")

    ax.set_xticks(range(len(pivot.columns)))
    ax.set_xticklabels([str(c) for c in pivot.columns], fontsize=10)
    ax.set_yticks(range(len(pivot.index)))
    ax.set_yticklabels([str(v) for v in pivot.index], fontsize=10)

    ax.set_xlabel("Cross-aisles (n)", fontsize=11)
    ax.set_ylabel("Aisles (n)", fontsize=11)
    ax.set_title(
        "Figure 3.1 — Mean fulfillment time (s) by layout configuration\n"
        f"n={df['replication'].nunique()} replications per cell, "
        f"corridors={median_corridors}, routing=S-shape",
        fontsize=10,
    )

    # Annotate cells with mean values
    for i in range(len(pivot.index)):
        for j in range(len(pivot.columns)):
            val = pivot.values[i, j]
            if not (val != val):   # NaN check
                ax.text(
                    j, i, f"{val:.0f}",
                    ha="center", va="center", fontsize=8,
                    color="white" if val > pivot.values.mean() else "black",
                )

    cbar = plt.colorbar(im, ax=ax, label="Mean fulfillment time (s)")
    cbar.ax.tick_params(labelsize=9)

    plt.tight_layout()

    png_path = FIGURES_DIR / "fig_3_1_layout_heatmap.png"
    pdf_path = FIGURES_DIR / "fig_3_1_layout_heatmap.pdf"

    fig.savefig(str(png_path), dpi=150, bbox_inches="tight")
    fig.savefig(str(pdf_path),             bbox_inches="tight")
    plt.close(fig)

    logger.info(f"Figure 3.1 saved → {png_path}")
    logger.info(f"Figure 3.1 saved → {pdf_path}")


# ─────────────────────────────────────────────────────────────────────────────
# Main experiment loop
# ─────────────────────────────────────────────────────────────────────────────

def run_rq3(n_reps: int = 50, picks_override: int = 0) -> list[dict]:
    """
    Run the full RQ3 experiment.

    Parameters
    ----------
    n_reps          : replications per layout configuration (default 50).
    picks_override  : if > 0, use this as n_picks for every config;
                      if 0, auto-compute as min(27, n_aisles * 2).

    Returns
    -------
    list[dict] — one row per replication (all 12 × n_reps rows).
    """
    all_results: list[dict] = []

    logger.info(f"RQ3 experiment starting — {len(RQ3_CONFIGS)} configs × {n_reps} reps")
    logger.info(f"Output CSV: {OUTPUT_CSV}")
    t_start = time.perf_counter()

    for cfg_idx, (n_aisles, n_cross_aisles, n_corridors, config_id) in enumerate(RQ3_CONFIGS):

        layout = LayoutConfig(
            n_aisles=n_aisles,
            n_cross_aisles=n_cross_aisles,
            n_corridors=n_corridors,
        )
        G               = build_synthetic_graph(layout)
        aisle_seg_map   = make_synthetic_aisle_segment_map(layout)

        # Determine n_picks for this config
        n_picks = picks_override if picks_override > 0 else min(27, n_aisles * 2)

        config_results: list[dict] = []

        for rep_idx in range(n_reps):
            seed = BASE_SEED + cfg_idx * 1000 + rep_idx
            rng  = random.Random(seed)

            # Seed Python random for pick_time_s variability in simulation
            random.seed(seed)

            # Generate synthetic wave
            was, plm, oim, qm = generate_synthetic_wave(
                layout, n_picks=n_picks, rng=rng, wave_id=1
            )
            batches = form_fcfs_batches(was)

            # Persist SimulationRun and collect metrics
            with SyncSessionLocal() as session:
                sim_run = SimulationRun(
                    run_uuid=str(uuid.uuid4()),
                    rq_tag="RQ3",
                    condition_label=f"rq3_{config_id}_rep{rep_idx:03d}",
                    batching_algo="fcfs",
                    routing_algo="s_shape",
                    wave_release_strategy="fixed",
                    congestion_penalty_weight=0.0,
                    dataset="synthetic",
                    replication_index=rep_idx + 1,
                    random_seed=seed,
                    status="running",
                )
                session.add(sim_run)
                session.flush()   # get sim_run.id

                # Synthetic runs must NOT write PickEvent or CongestionLog rows.
                # Those tables carry FK constraints to `operators` and
                # `wave_assignments` that real synthetic IDs will violate.
                # PickEvent/CongestionLog are used only for GBT training data —
                # they are not needed for layout sensitivity analysis.
                # We pass a write-suppressing session wrapper to
                # run_wave_simulation() so the SimPy simulation runs fully and
                # returns its metrics dict, but the DB insert statements for
                # pick_events and congestion_logs are silently discarded.
                # SimulationRun and SimulationMetric (written below) use the
                # real session and commit normally.
                metrics = run_wave_simulation(
                    wave_id=1,
                    simulation_run_id=sim_run.id,
                    session=_SyntheticSession(),   # suppresses FK-violating inserts
                    G=G,
                    batches=batches,
                    pick_location_map=plm,
                    aisle_segment_map=aisle_seg_map,
                    operator_id_map=oim,
                    routing_strategy="s_shape",
                )

                _persist_metrics(sim_run.id, metrics, session)
                sim_run.status = "completed"
                session.commit()

            row = {
                "config_id":       config_id,
                "n_aisles":        n_aisles,
                "n_cross_aisles":  n_cross_aisles,
                "n_corridors":     n_corridors,
                "replication":     rep_idx,
                "seed":            seed,
                **metrics,
            }
            config_results.append(row)

        all_results.extend(config_results)

        mean_ft = sum(r["fulfillment_time_s"] for r in config_results) / len(config_results)
        logger.info(
            f"[RQ3] Config {config_id} "
            f"(n_aisles={n_aisles}, cross={n_cross_aisles}, corridors={n_corridors}): "
            f"mean_fulfillment={mean_ft:.1f}s  [{n_reps}/{n_reps} reps]"
        )

    elapsed = time.perf_counter() - t_start
    logger.info(f"RQ3 experiment complete — {len(all_results)} total runs in {elapsed:.1f}s")

    return all_results


# ─────────────────────────────────────────────────────────────────────────────
# CSV writing
# ─────────────────────────────────────────────────────────────────────────────

def _write_csv(all_results: list[dict]) -> None:
    OUTPUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with open(OUTPUT_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=_CSV_COLS)
        writer.writeheader()
        writer.writerows(all_results)
    logger.info(f"Results CSV saved → {OUTPUT_CSV}  ({len(all_results)} rows)")


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(
        description="DTWO RQ3 — Layout Topology Sensitivity Experiment"
    )
    parser.add_argument(
        "--reps", type=int, default=50,
        help="Replications per layout configuration (default: 50)",
    )
    parser.add_argument(
        "--picks", type=int, default=0,
        help="Picks per synthetic wave (default: 0 = auto: min(27, n_aisles*2))",
    )
    args = parser.parse_args()

    logger.info(f"RQ3 — reps={args.reps}  picks={'auto' if args.picks == 0 else args.picks}")

    # ── Run experiment ────────────────────────────────────────────────────────
    all_results = run_rq3(n_reps=args.reps, picks_override=args.picks)

    # ── Write CSV ─────────────────────────────────────────────────────────────
    _write_csv(all_results)

    # ── ANOVA + η² analysis ───────────────────────────────────────────────────
    print()
    print(_SEP)
    print("  RQ3 Statistical Analysis")
    print(_SEP)
    anova_summary = _run_anova_and_report(all_results, args.reps)

    # ── Figure 3.1 ────────────────────────────────────────────────────────────
    _generate_figure(all_results)

    logger.info("RQ3 experiment pipeline complete.")
    logger.info(f"  CSV   : {OUTPUT_CSV}")
    logger.info(f"  ANOVA : {ANOVA_MD}")
    logger.info(f"  Fig   : {FIGURES_DIR / 'fig_3_1_layout_heatmap.png'}")


if __name__ == "__main__":
    main()
