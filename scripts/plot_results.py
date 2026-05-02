"""
DTWO Plot Results — S11
========================
Generates three publication-quality SVG figures from RQ1/RQ2 experiment CSVs.

Figure 2.1 — RQ1 Bar Chart
    Three-condition bar chart (FCFS, Sequential, DTWO Joint) across four primary
    metrics, with 95% CI error bars (n=50 per condition).

Figure 3.1 — RQ2 Ablation Boxplot
    Four-condition boxplot (No Awareness, Static, Post-hoc, ML-Predictive)
    for congestion index and fulfillment time (n=50 per condition).

Figure 2.2 — RQ1 Convergence Line
    Fulfillment time and congestion index by replication index across three
    conditions — shows within-experiment stability / convergence.

Outputs saved to:
    output/figures/fig2_1_rq1_bar_chart.svg
    output/figures/fig3_1_rq2_ablation_boxplot.svg
    output/figures/fig2_2_rq1_convergence.svg

Execution (from project/codebase/ with venv active):
    python scripts/plot_results.py

Style conventions (thesis-overview.md / voice-and-style.md):
    - Elsevier EAAI journal style
    - Axis labels with units
    - n= in caption (embedded in subtitle)
    - 95% CI as error bars on bar charts
    - Colour-blind-safe palette (Okabe-Ito)
"""
from __future__ import annotations

import warnings
from pathlib import Path

import matplotlib
matplotlib.use("Agg")   # non-interactive backend for server / CI use
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np
import pandas as pd

# ── Paths ──────────────────────────────────────────────────────────────────────
_SCRIPTS_DIR  = Path(__file__).resolve().parent
_CODEBASE     = _SCRIPTS_DIR.parent
_PROJECT      = _CODEBASE.parent
_OUTPUT       = _PROJECT.parent / "output"
_RESULTS_DIR  = _OUTPUT / "results"
_FIGURES_DIR  = _OUTPUT / "figures"

RQ1_CSV = _RESULTS_DIR / "rq1_joint.csv"
RQ2_CSV = _RESULTS_DIR / "rq2_ablation.csv"

# ── Colour-blind-safe palette (Okabe-Ito, 2008) ───────────────────────────────
# https://jfly.uni-koeln.de/color/
OI_ORANGE  = "#E69F00"
OI_SKYBLUE = "#56B4E9"
OI_GREEN   = "#009E73"
OI_YELLOW  = "#F0E442"
OI_BLUE    = "#0072B2"
OI_RED     = "#D55E00"
OI_PINK    = "#CC79A7"
OI_BLACK   = "#000000"

RQ1_COLOURS = [OI_ORANGE, OI_SKYBLUE, OI_BLUE]
RQ2_COLOURS = [OI_ORANGE, OI_SKYBLUE, OI_GREEN, OI_BLUE]

# ── Global matplotlib style ───────────────────────────────────────────────────
plt.rcParams.update({
    "font.family":       "sans-serif",
    "font.size":         10,
    "axes.titlesize":    11,
    "axes.labelsize":    10,
    "xtick.labelsize":   9,
    "ytick.labelsize":   9,
    "legend.fontsize":   9,
    "figure.dpi":        150,
    "axes.spines.top":   False,
    "axes.spines.right": False,
    "axes.grid":         True,
    "grid.linestyle":    "--",
    "grid.alpha":        0.4,
    "grid.color":        "#cccccc",
})


# ── Bootstrap CI helper ───────────────────────────────────────────────────────

def bootstrap_ci(
    data: np.ndarray,
    n_boot: int = 2_000,
    ci: float = 0.95,
    rng_seed: int = 42,
) -> tuple[float, float]:
    """Percentile bootstrap 95% CI for the mean."""
    rng  = np.random.default_rng(rng_seed)
    data = np.asarray(data, dtype=float)
    n    = len(data)
    if n < 2:
        return (float("nan"), float("nan"))
    boot = [np.mean(rng.choice(data, size=n, replace=True)) for _ in range(n_boot)]
    alpha = (1.0 - ci) / 2.0
    lo, hi = np.quantile(boot, [alpha, 1.0 - alpha])
    return float(lo), float(hi)


# ── Figure 2.1 — RQ1 Bar Chart ────────────────────────────────────────────────

def plot_rq1_bar(df: pd.DataFrame, out_path: Path) -> None:
    """
    Four-metric grouped bar chart comparing FCFS, Sequential, and DTWO Joint.
    95% CI error bars derived from bootstrap resampling.
    """
    conditions = ["fcfs_baseline", "sequential", "dtwo_joint"]
    labels     = ["FCFS Baseline", "Sequential", "DTWO Joint"]

    metrics = [
        ("fulfillment_time_s",       "Fulfillment\nTime (s)",         False),
        ("congestion_index",         "Congestion\nIndex",             False),
        ("labor_utilization",        "Labor\nUtilization",            True),
        ("throughput_lines_per_min", "Throughput\n(lines min⁻¹)",     True),
    ]

    n_metrics = len(metrics)
    fig, axes = plt.subplots(1, n_metrics, figsize=(12, 4.5), constrained_layout=True)

    for ax_idx, (metric, ylabel, _hib) in enumerate(metrics):
        ax = axes[ax_idx]
        means, lo_errs, hi_errs = [], [], []
        for cond in conditions:
            sub = df[df["condition"] == cond][metric].dropna().to_numpy()
            m   = float(np.mean(sub)) if len(sub) > 0 else float("nan")
            lo, hi = bootstrap_ci(sub) if len(sub) > 1 else (m, m)
            means.append(m)
            lo_errs.append(m - lo if not np.isnan(lo) else 0.0)
            hi_errs.append(hi - m if not np.isnan(hi) else 0.0)

        x = np.arange(len(conditions))
        bars = ax.bar(
            x, means,
            color=RQ1_COLOURS,
            edgecolor="white",
            linewidth=0.8,
            width=0.55,
            zorder=3,
        )
        ax.errorbar(
            x, means,
            yerr=[lo_errs, hi_errs],
            fmt="none",
            color="#333333",
            capsize=5,
            linewidth=1.2,
            zorder=4,
        )
        ax.set_xticks(x)
        ax.set_xticklabels(labels, rotation=15, ha="right")
        ax.set_ylabel(ylabel)
        ax.set_title(ylabel.replace("\n", " "), pad=6)
        ax.set_xlim(-0.5, len(conditions) - 0.5)

        # Annotate bar tops
        for bar, mean_val in zip(bars, means):
            if not np.isnan(mean_val):
                ax.text(
                    bar.get_x() + bar.get_width() / 2.0,
                    bar.get_height() + bar.get_height() * 0.01,
                    f"{mean_val:.3f}",
                    ha="center", va="bottom", fontsize=7.5, color="#444444",
                )

    # Legend
    legend_patches = [
        mpatches.Patch(facecolor=c, label=l)
        for c, l in zip(RQ1_COLOURS, labels)
    ]
    fig.legend(
        handles=legend_patches,
        loc="lower center",
        ncol=3,
        frameon=False,
        bbox_to_anchor=(0.5, -0.04),
    )

    fig.suptitle(
        "Figure 2.1 — RQ1: Joint vs Sequential Optimization\n"
        "n = 50 replications per condition | Error bars = 95% CI (bootstrap)",
        fontsize=10, y=1.02,
    )

    _FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, format="svg", bbox_inches="tight")
    plt.close(fig)
    print(f"  ✓ Figure 2.1 saved → {out_path.name}")


# ── Figure 3.1 — RQ2 Ablation Boxplot ────────────────────────────────────────

def plot_rq2_boxplot(df: pd.DataFrame, out_path: Path) -> None:
    """
    Two-panel boxplot: congestion index (left) and fulfillment time (right)
    across four ablation conditions.
    """
    conditions = ["no_awareness", "static_penalty", "posthoc_penalty", "ml_predictive"]
    labels     = ["No\nAwareness", "Static\nPenalty", "Post-hoc\nPenalty", "ML\nPredictive"]

    metrics = [
        ("congestion_index",    "Congestion Index"),
        ("fulfillment_time_s",  "Fulfillment Time (s)"),
    ]

    fig, axes = plt.subplots(1, 2, figsize=(10, 5), constrained_layout=True)

    for ax_idx, (metric, ylabel) in enumerate(metrics):
        ax = axes[ax_idx]
        data_groups = []
        for cond in conditions:
            sub = df[df["condition"] == cond][metric].dropna().to_numpy()
            data_groups.append(sub)

        bp = ax.boxplot(
            data_groups,
            patch_artist=True,
            notch=False,
            medianprops=dict(color="black", linewidth=1.5),
            whiskerprops=dict(linewidth=1.0),
            capprops=dict(linewidth=1.0),
            flierprops=dict(marker="o", markersize=3, alpha=0.5),
            widths=0.5,
            zorder=3,
        )
        for patch, colour in zip(bp["boxes"], RQ2_COLOURS):
            patch.set_facecolor(colour)
            patch.set_alpha(0.75)

        ax.set_xticks(range(1, len(conditions) + 1))
        ax.set_xticklabels(labels)
        ax.set_ylabel(ylabel)
        ax.set_title(ylabel, pad=6)

    # Legend
    legend_patches = [
        mpatches.Patch(facecolor=c, alpha=0.75, label=l)
        for c, l in zip(RQ2_COLOURS, ["No Awareness", "Static Penalty", "Post-hoc Penalty", "ML Predictive"])
    ]
    fig.legend(
        handles=legend_patches,
        loc="lower center",
        ncol=4,
        frameon=False,
        bbox_to_anchor=(0.5, -0.06),
    )

    fig.suptitle(
        "Figure 3.1 — RQ2: ML Congestion Predictor Ablation Study\n"
        "n = 50 replications per condition | Boxes = IQR, whiskers = 1.5×IQR",
        fontsize=10, y=1.02,
    )

    _FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, format="svg", bbox_inches="tight")
    plt.close(fig)
    print(f"  ✓ Figure 3.1 saved → {out_path.name}")


# ── Figure 2.2 — RQ1 Convergence Line ────────────────────────────────────────

def plot_rq1_convergence(df: pd.DataFrame, out_path: Path) -> None:
    """
    Line chart showing fulfillment time and congestion index by replication index
    across three RQ1 conditions — demonstrates within-experiment stability.
    """
    conditions = ["fcfs_baseline", "sequential", "dtwo_joint"]
    labels     = ["FCFS Baseline", "Sequential", "DTWO Joint"]

    metrics = [
        ("fulfillment_time_s", "Fulfillment Time (s)"),
        ("congestion_index",   "Congestion Index"),
    ]

    fig, axes = plt.subplots(1, 2, figsize=(11, 4.5), constrained_layout=True)

    for ax_idx, (metric, ylabel) in enumerate(metrics):
        ax = axes[ax_idx]
        for cond, label, colour in zip(conditions, labels, RQ1_COLOURS):
            sub = df[df["condition"] == cond].sort_values("replication_index")
            if sub.empty:
                continue
            x = sub["replication_index"].to_numpy()
            y = sub[metric].to_numpy()
            ax.plot(x, y, color=colour, label=label, linewidth=1.5, alpha=0.9)
            # Rolling mean (window=5) where n > 5
            if len(y) >= 5:
                from numpy.lib.stride_tricks import sliding_window_view
                sw = sliding_window_view(y, window_shape=5)
                rm = sw.mean(axis=1)
                rm_x = x[4:]
                ax.plot(rm_x, rm, color=colour, linewidth=2.5, linestyle="--", alpha=0.6)

        ax.set_xlabel("Replication Index")
        ax.set_ylabel(ylabel)
        ax.set_title(ylabel, pad=6)
        ax.legend(frameon=False)

    fig.suptitle(
        "Figure 2.2 — RQ1: Convergence by Replication\n"
        "n = 50 replications per condition | Dashed = 5-replication rolling mean",
        fontsize=10, y=1.02,
    )

    _FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, format="svg", bbox_inches="tight")
    plt.close(fig)
    print(f"  ✓ Figure 2.2 saved → {out_path.name}")


# ── Main ───────────────────────────────────────────────────────────────────────

def main() -> None:
    print("\n  DTWO Plot Results")
    print("  " + "═" * 50)

    rq1_df = pd.DataFrame()
    rq2_df = pd.DataFrame()

    if RQ1_CSV.exists():
        rq1_df = pd.read_csv(RQ1_CSV)
        print(f"\n  RQ1: {len(rq1_df):,} rows loaded from {RQ1_CSV.name}")
    else:
        print(f"\n⚠  RQ1 CSV not found: {RQ1_CSV}")
        print("   Run scripts/run_rq1_joint.py first.")

    if RQ2_CSV.exists():
        rq2_df = pd.read_csv(RQ2_CSV)
        print(f"  RQ2: {len(rq2_df):,} rows loaded from {RQ2_CSV.name}")
    else:
        print(f"\n⚠  RQ2 CSV not found: {RQ2_CSV}")
        print("   Run scripts/run_rq2_ablation.py first.")

    _FIGURES_DIR.mkdir(parents=True, exist_ok=True)

    if not rq1_df.empty:
        plot_rq1_bar(
            rq1_df,
            _FIGURES_DIR / "fig2_1_rq1_bar_chart.svg",
        )
        plot_rq1_convergence(
            rq1_df,
            _FIGURES_DIR / "fig2_2_rq1_convergence.svg",
        )
    else:
        print("  ⚠  Skipping RQ1 figures — no data.")

    if not rq2_df.empty:
        plot_rq2_boxplot(
            rq2_df,
            _FIGURES_DIR / "fig3_1_rq2_ablation_boxplot.svg",
        )
    else:
        print("  ⚠  Skipping RQ2 figures — no data.")

    print()
    print(f"  All figures → {_FIGURES_DIR}")
    print()


if __name__ == "__main__":
    main()
