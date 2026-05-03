"""
RQ4 Adaptive Wave-Release Strategies Experiment
================================================

Design:
  4 strategies × 3 demand profiles × 30 replications = 360 shift simulations.

Strategies:
  fixed_10min          — release every 10 min (baseline)
  fixed_20min          — release every 20 min (baseline)
  threshold_adaptive   — release when queue ≥ TROLLEY_CAPACITY or 15-min safety timer
  dt_adaptive          — release when picker capacity available + 5-min cooldown

Demand profiles:
  steady_state         — 200 orders, Poisson inter-arrivals over 8-h shift
  morning_peak         — 200 orders, 70% in first 2 h
  flash_burst          — 300 orders in first 15 min

Metrics (per shift):
  gini_coefficient              — picker workload fairness (0=equal, 1=maximally unequal)
  session_completion_time_s     — wall-clock shift completion time (s)
  mean_wave_fulfillment_s       — mean per-wave fulfillment time (s)
  labor_utilization             — mean picker utilization across waves [0, 1]
  n_waves_released              — total waves dispatched in shift
  throughput_lines_per_min      — total picks / session_completion_time in minutes
  total_picks                   — total pick lines completed

Statistics (per metric):
  Kruskal-Wallis H across 4 strategies.
  Mann-Whitney U (pairwise) + Cliff's delta for each strategy pair.

Outputs:
  OUTPUT_DIR/rq4_wave_release_results.csv   — full 360-row result table
  OUTPUT_DIR/rq4_stats_summary.md           — KW + MW + Cliff's delta tables
  OUTPUT_DIR/figures/fig_4_1_gini_bars.png  — Figure 4.1 (PNG, 150 dpi)
  OUTPUT_DIR/figures/fig_4_1_gini_bars.pdf  — Figure 4.1 (PDF, for LaTeX)

DB persistence:
  SimulationRun + SimulationMetric rows written when DB is available.
  Gracefully skipped when DB is unreachable.

Seed:
  BASE_SEED = 4000 (RQ4).  rep k, strategy s, profile p →
  seed = BASE_SEED + k * 100 + strategy_idx * 10 + profile_idx
"""
from __future__ import annotations

import argparse
import csv
import itertools
import random
import sys
from pathlib import Path
from typing import Any

# ── path bootstrap ─────────────────────────────────────────────────────────────
_CODEBASE = Path(__file__).resolve().parent.parent
if str(_CODEBASE) not in sys.path:
    sys.path.insert(0, str(_CODEBASE))

# ── project imports ────────────────────────────────────────────────────────────
from config import OUTPUT_DIR
from simulation.layout_generator import (
    LayoutConfig,
    build_synthetic_graph,
    make_synthetic_aisle_segment_map,
)
from simulation.wave_release import (
    STRATEGIES,
    cliffs_delta,
    generate_order_arrivals,
    gini_coefficient,
    run_shift_simulation,
)

# ── optional DB imports ────────────────────────────────────────────────────────
try:
    from db.models import SimulationMetric, SimulationRun
    from db.session import SyncSessionLocal
    _DB_AVAILABLE = True
except Exception:
    _DB_AVAILABLE = False

# ── optional scipy / matplotlib ───────────────────────────────────────────────
try:
    from scipy import stats as _scipy_stats
    _SCIPY_OK = True
except ImportError:
    _SCIPY_OK = False

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    _MPL_OK = True
except ImportError:
    _MPL_OK = False

try:
    import pandas as pd
    _PD_OK = True
except ImportError:
    _PD_OK = False

# ── experiment constants ───────────────────────────────────────────────────────
BASE_SEED = 4000
N_REPS_DEFAULT = 30
N_PICKERS = 5

STRATEGY_NAMES: list[str] = [
    "fixed_10min",
    "fixed_20min",
    "threshold_adaptive",
    "dt_adaptive",
]
DEMAND_PROFILES: list[str] = [
    "steady_state",
    "morning_peak",
    "flash_burst",
]

# 18-aisle synthetic layout (mid-size warehouse, RQ4 standard)
_LAYOUT_CFG = LayoutConfig(n_aisles=18, n_cross_aisles=2, n_corridors=3)

# ── session suppressor (same pattern as run_rq3_layout.py) ────────────────────

class _SyntheticSession:
    """Discards PickEvent / CongestionLog inserts that would violate FKs."""
    def execute(self, *args: Any, **kwargs: Any) -> None:
        pass

    def flush(self) -> None:
        pass


# ── DB persistence helper ──────────────────────────────────────────────────────

def _persist_metrics(
    strategy: str,
    profile: str,
    rep: int,
    seed: int,
    metrics: dict[str, float | int],
) -> None:
    """Write SimulationRun + 4 SimulationMetric rows to the live DB."""
    if not _DB_AVAILABLE:
        return
    try:
        with SyncSessionLocal() as session:
            run = SimulationRun(
                rq_tag="RQ4",
                condition_label=f"{strategy}__{profile}",
                wave_release_strategy=strategy,
                dataset=profile,
                replication_index=rep,
                random_seed=seed,
                status="completed",
            )
            session.add(run)
            session.flush()  # populate run.id

            _METRIC_UNITS = {
                "gini_coefficient":         "dimensionless",
                "session_completion_time_s": "s",
                "labor_utilization":         "dimensionless",
                "throughput_lines_per_min":  "lines/min",
            }
            for metric_name, unit in _METRIC_UNITS.items():
                session.add(
                    SimulationMetric(
                        run_id=run.id,
                        metric_name=metric_name,
                        value=float(metrics[metric_name]),
                        unit=unit,
                    )
                )
            session.commit()
    except Exception as exc:
        print(f"  [DB skip] {exc}", file=sys.stderr)


# ── one-shot shift runner ──────────────────────────────────────────────────────

def _run_one(
    strategy: str,
    profile: str,
    rep: int,
    G: Any,
    layout: LayoutConfig,
    asm: dict,
    strategy_idx: int,
    profile_idx: int,
) -> dict[str, Any]:
    seed = BASE_SEED + rep * 100 + strategy_idx * 10 + profile_idx
    rng = random.Random(seed)

    arrivals = generate_order_arrivals(profile, rng)
    metrics = run_shift_simulation(
        strategy_fn=STRATEGIES[strategy],
        arrivals=arrivals,
        G=G,
        layout=layout,
        aisle_seg_map=asm,
        rng=rng,
        n_pickers=N_PICKERS,
        sim_run_id_base=seed,
    )
    _persist_metrics(strategy, profile, rep, seed, metrics)

    return {
        "strategy": strategy,
        "demand_profile": profile,
        "rep": rep,
        "seed": seed,
        **metrics,
    }


# ── statistics ─────────────────────────────────────────────────────────────────

def _kruskal_wallis(groups: dict[str, list[float]], metric: str) -> dict[str, Any]:
    """Kruskal-Wallis H test across strategy groups."""
    arrays = [groups[s] for s in STRATEGY_NAMES if groups[s]]
    if not _SCIPY_OK or len(arrays) < 2:
        return {"H": float("nan"), "p": float("nan")}
    h, p = _scipy_stats.kruskal(*arrays)
    return {"metric": metric, "H": round(h, 3), "p": round(p, 6)}


def _pairwise_mw(groups: dict[str, list[float]]) -> list[dict[str, Any]]:
    """Mann-Whitney U + Cliff's delta for all strategy pairs."""
    rows = []
    for s1, s2 in itertools.combinations(STRATEGY_NAMES, 2):
        x, y = groups[s1], groups[s2]
        if not x or not y:
            continue
        if _SCIPY_OK:
            u_stat, p = _scipy_stats.mannwhitneyu(x, y, alternative="two-sided")
        else:
            u_stat, p = float("nan"), float("nan")
        d = cliffs_delta(x, y)
        # magnitude label (Romano et al. 2006)
        ad = abs(d)
        mag = "negligible" if ad < 0.147 else ("small" if ad < 0.33 else ("medium" if ad < 0.474 else "large"))
        rows.append({
            "strategy_a": s1,
            "strategy_b": s2,
            "U": round(u_stat, 1) if not (isinstance(u_stat, float) and u_stat != u_stat) else "nan",
            "p": round(p, 6),
            "sig": "***" if p < 0.001 else ("**" if p < 0.01 else ("*" if p < 0.05 else "n.s.")),
            "cliffs_d": round(d, 3),
            "magnitude": mag,
        })
    return rows


def _compute_stats(rows: list[dict]) -> dict[str, Any]:
    """Aggregate metrics by strategy and run all statistical tests."""
    metrics_of_interest = [
        "gini_coefficient",
        "session_completion_time_s",
        "mean_wave_fulfillment_s",
        "labor_utilization",
        "throughput_lines_per_min",
    ]
    results: dict[str, Any] = {}

    for metric in metrics_of_interest:
        groups: dict[str, list[float]] = {s: [] for s in STRATEGY_NAMES}
        for r in rows:
            groups[r["strategy"]].append(float(r[metric]))

        kw = _kruskal_wallis(groups, metric)
        pw = _pairwise_mw(groups)

        # per-strategy descriptives
        desc: dict[str, dict] = {}
        for s in STRATEGY_NAMES:
            vals = groups[s]
            if vals:
                vals_sorted = sorted(vals)
                n = len(vals)
                mean = sum(vals) / n
                # 95% CI via t-distribution (normal approximation for n≥30)
                if _SCIPY_OK and n >= 2:
                    se = _scipy_stats.sem(vals)
                    ci_lo, ci_hi = _scipy_stats.t.interval(0.95, df=n - 1, loc=mean, scale=se)
                else:
                    ci_lo, ci_hi = mean, mean
                desc[s] = {
                    "n": n,
                    "mean": round(mean, 4),
                    "median": round(vals_sorted[n // 2], 4),
                    "sd": round(
                        (sum((v - mean) ** 2 for v in vals) / max(n - 1, 1)) ** 0.5, 4
                    ),
                    "ci95_lo": round(ci_lo, 4),
                    "ci95_hi": round(ci_hi, 4),
                }
            else:
                desc[s] = {}

        results[metric] = {"kruskal_wallis": kw, "pairwise": pw, "descriptives": desc}

    return results


# ── markdown report ────────────────────────────────────────────────────────────

def _write_stats_md(stats: dict, out_path: Path) -> None:
    """Write rq4_stats_summary.md."""
    lines = [
        "# RQ4 Statistical Summary — Adaptive Wave-Release Strategies",
        "",
        "**Experiment:** 4 strategies × 3 demand profiles × 30 replications = 360 shifts",
        "**Significance threshold:** p < 0.01",
        "**Effect size:** Cliff's δ (|δ| < 0.147 negligible, < 0.33 small, < 0.474 medium, ≥ 0.474 large)",
        "",
    ]

    for metric, data in stats.items():
        kw = data["kruskal_wallis"]
        desc = data["descriptives"]

        lines += [
            f"## {metric.replace('_', ' ').title()}",
            "",
            f"**Kruskal-Wallis H({len(STRATEGY_NAMES) - 1}) = {kw.get('H', 'nan')}, "
            f"p = {kw.get('p', 'nan')}**",
            "",
            "### Descriptive Statistics (n = 90 per strategy, all profiles pooled)",
            "",
            "| Strategy | n | Mean | Median | SD | 95% CI |",
            "|----------|---|------|--------|----|--------|",
        ]
        for s in STRATEGY_NAMES:
            d = desc.get(s, {})
            if d:
                lines.append(
                    f"| {s} | {d['n']} | {d['mean']} | {d['median']} | {d['sd']} "
                    f"| [{d['ci95_lo']}, {d['ci95_hi']}] |"
                )

        lines += [
            "",
            "### Pairwise Mann-Whitney U + Cliff's δ",
            "",
            "| Strategy A | Strategy B | U | p | sig | Cliff's δ | Magnitude |",
            "|------------|------------|---|---|-----|-----------|-----------|",
        ]
        for pw in data["pairwise"]:
            lines.append(
                f"| {pw['strategy_a']} | {pw['strategy_b']} | {pw['U']} "
                f"| {pw['p']} | {pw['sig']} | {pw['cliffs_d']} | {pw['magnitude']} |"
            )
        lines.append("")

    out_path.write_text("\n".join(lines))
    print(f"  [stats] Saved → {out_path.name}")


# ── Figure 4.1 ────────────────────────────────────────────────────────────────

def _make_figure_4_1(rows: list[dict], fig_dir: Path) -> None:
    """Grouped bar chart: mean Gini by strategy × demand profile."""
    if not _MPL_OK:
        print("  [fig] matplotlib not available — skipping Figure 4.1")
        return

    profiles = DEMAND_PROFILES
    strategies = STRATEGY_NAMES
    n_profiles = len(profiles)
    n_strategies = len(strategies)

    # Aggregate means and CIs
    means: dict[str, dict[str, float]] = {s: {} for s in strategies}
    ci_lo: dict[str, dict[str, float]] = {s: {} for s in strategies}
    ci_hi: dict[str, dict[str, float]] = {s: {} for s in strategies}

    for s in strategies:
        for p in profiles:
            vals = [
                float(r["gini_coefficient"])
                for r in rows
                if r["strategy"] == s and r["demand_profile"] == p
            ]
            n = len(vals)
            if n == 0:
                means[s][p] = 0.0
                ci_lo[s][p] = 0.0
                ci_hi[s][p] = 0.0
                continue
            mean = sum(vals) / n
            if _SCIPY_OK and n >= 2:
                se = _scipy_stats.sem(vals)
                lo, hi = _scipy_stats.t.interval(0.95, df=n - 1, loc=mean, scale=se)
            else:
                lo, hi = mean, mean
            means[s][p] = mean
            ci_lo[s][p] = mean - lo
            ci_hi[s][p] = hi - mean

    # Plot
    fig, ax = plt.subplots(figsize=(10, 5))
    x = np.arange(n_profiles)
    width = 0.18
    offsets = np.linspace(-(n_strategies - 1) / 2, (n_strategies - 1) / 2, n_strategies) * width

    colors = ["#4C72B0", "#DD8452", "#55A868", "#C44E52"]
    labels_display = ["Fixed-10min", "Fixed-20min", "Threshold-Adaptive", "DT-Adaptive"]

    for i, (s, color, label) in enumerate(zip(strategies, colors, labels_display)):
        vals = [means[s][p] for p in profiles]
        errs_lo = [ci_lo[s][p] for p in profiles]
        errs_hi = [ci_hi[s][p] for p in profiles]
        ax.bar(
            x + offsets[i], vals, width,
            label=label, color=color, alpha=0.85,
            yerr=[errs_lo, errs_hi], capsize=4, error_kw={"linewidth": 1.2},
        )

    profile_labels = ["Steady-State\n(n=30)", "Morning-Peak\n(n=30)", "Flash-Burst\n(n=30)"]
    ax.set_xticks(x)
    ax.set_xticklabels(profile_labels, fontsize=11)
    ax.set_ylabel("Mean Gini Coefficient (± 95% CI)", fontsize=12)
    ax.set_xlabel("Demand Profile", fontsize=12)
    ax.set_title(
        "Figure 4.1 — Picker Workload Fairness by Wave-Release Strategy\n"
        "and Demand Profile (Gini Coefficient; lower = more equal)",
        fontsize=12, pad=10,
    )
    ax.legend(loc="upper right", fontsize=10, framealpha=0.9)
    ax.set_ylim(0.0, 1.0)
    ax.yaxis.grid(True, linestyle="--", alpha=0.5)
    ax.set_axisbelow(True)

    fig.tight_layout()
    fig_dir.mkdir(parents=True, exist_ok=True)

    png_path = fig_dir / "fig_4_1_gini_bars.png"
    pdf_path = fig_dir / "fig_4_1_gini_bars.pdf"
    fig.savefig(png_path, dpi=150, bbox_inches="tight")
    fig.savefig(pdf_path, bbox_inches="tight")
    plt.close(fig)
    print(f"  [fig] Saved → {png_path.name} + {pdf_path.name}")


# ── main ───────────────────────────────────────────────────────────────────────

def main(n_reps: int = N_REPS_DEFAULT) -> None:
    print(f"\n{'='*70}")
    print(f"  RQ4 Wave-Release Experiment — {len(STRATEGY_NAMES)} strategies × "
          f"{len(DEMAND_PROFILES)} profiles × {n_reps} reps = "
          f"{len(STRATEGY_NAMES) * len(DEMAND_PROFILES) * n_reps} shifts")
    print(f"  BASE_SEED={BASE_SEED}   layout={_LAYOUT_CFG.n_aisles} aisles")
    print(f"  DB={'available' if _DB_AVAILABLE else 'unavailable (CSV-only mode)'}")
    print(f"{'='*70}\n")

    # Build layout once
    G   = build_synthetic_graph(_LAYOUT_CFG)
    asm = make_synthetic_aisle_segment_map(_LAYOUT_CFG)

    all_rows: list[dict] = []

    for s_idx, strategy in enumerate(STRATEGY_NAMES):
        for p_idx, profile in enumerate(DEMAND_PROFILES):
            group_rows = []
            for rep in range(n_reps):
                row = _run_one(
                    strategy=strategy,
                    profile=profile,
                    rep=rep,
                    G=G,
                    layout=_LAYOUT_CFG,
                    asm=asm,
                    strategy_idx=s_idx,
                    profile_idx=p_idx,
                )
                group_rows.append(row)

            mean_gini = sum(r["gini_coefficient"] for r in group_rows) / len(group_rows)
            mean_waves = sum(r["n_waves_released"] for r in group_rows) / len(group_rows)
            print(
                f"  [{strategy:25s}] [{profile:15s}]: "
                f"gini={mean_gini:.3f}  waves={mean_waves:.1f}  "
                f"[{n_reps}/{n_reps} reps]"
            )
            all_rows.extend(group_rows)

    # ── Write CSV ──────────────────────────────────────────────────────────────
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = OUTPUT_DIR / "rq4_wave_release_results.csv"
    fieldnames = [
        "strategy", "demand_profile", "rep", "seed",
        "gini_coefficient", "session_completion_time_s",
        "mean_wave_fulfillment_s", "labor_utilization",
        "n_waves_released", "throughput_lines_per_min", "total_picks",
    ]
    with open(csv_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(all_rows)
    print(f"\n  [csv] Saved → {csv_path.name}  ({len(all_rows)} rows)")

    # ── Statistics ─────────────────────────────────────────────────────────────
    stats = _compute_stats(all_rows)
    stats_path = OUTPUT_DIR / "rq4_stats_summary.md"
    _write_stats_md(stats, stats_path)

    # Print headline Gini KW result
    kw_gini = stats["gini_coefficient"]["kruskal_wallis"]
    print(f"\n  [KW] Gini coefficient: H={kw_gini.get('H', 'nan')}, p={kw_gini.get('p', 'nan')}")

    # ── Figure 4.1 ─────────────────────────────────────────────────────────────
    fig_dir = OUTPUT_DIR / "figures"
    _make_figure_4_1(all_rows, fig_dir)

    print(f"\n{'='*70}")
    print(f"  RQ4 complete — {len(all_rows)} shifts simulated")
    print(f"{'='*70}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="RQ4 Wave-Release Strategies Experiment")
    parser.add_argument(
        "--reps", type=int, default=N_REPS_DEFAULT,
        help=f"Replications per strategy-profile cell (default: {N_REPS_DEFAULT})"
    )
    args = parser.parse_args()
    main(n_reps=args.reps)
