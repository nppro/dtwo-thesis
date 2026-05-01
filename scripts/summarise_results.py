"""
DTWO Results Summariser — S11
==============================
Reads output/results/rq1_joint.csv and output/results/rq2_ablation.csv,
computes Wilcoxon signed-rank tests, Cliff's delta effect sizes, 95% CIs,
and writes publication-ready summary files to output/results/.

Outputs
-------
    output/results/rq1_table.csv        — RQ1 per-condition metric table
    output/results/rq2_table.csv        — RQ2 per-condition metric table
    output/results/rq1_stats.csv        — RQ1 pairwise Wilcoxon + Cliff's δ
    output/results/rq2_stats.csv        — RQ2 pairwise Wilcoxon + Cliff's δ
    output/results/rq1_rq2_summary.md   — Combined narrative summary

Execution (from project/codebase/ with venv active):
    python scripts/summarise_results.py

Statistical reporting standard (Elsevier EAAI / thesis-overview.md):
    - Wilcoxon signed-rank: W-statistic, p-value, Cliff's δ
    - Significance threshold: p < 0.01
    - Effect sizes: negligible (<0.147), small (<0.330), medium (<0.474), large (≥0.474)
    - 95% CI via bootstrap (2,000 resamples)
"""
from __future__ import annotations

import csv
import sys
import warnings
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

# ── Paths ──────────────────────────────────────────────────────────────────────
_SCRIPTS_DIR = Path(__file__).resolve().parent
_CODEBASE    = _SCRIPTS_DIR.parent
_PROJECT     = _CODEBASE.parent
_OUTPUT      = _PROJECT.parent / "output"
_RESULTS_DIR = _OUTPUT / "results"

RQ1_CSV = _RESULTS_DIR / "rq1_joint.csv"
RQ2_CSV = _RESULTS_DIR / "rq2_ablation.csv"

# ── Metric columns of interest ─────────────────────────────────────────────────
METRICS = [
    "fulfillment_time_s",
    "total_travel_cm",
    "congestion_index",
    "labor_utilization",
    "throughput_lines_per_min",
    "wave_balance_score",
]

METRIC_LABELS = {
    "fulfillment_time_s":       "Fulfillment Time (s)",
    "total_travel_cm":          "Travel Distance (cm)",
    "congestion_index":         "Congestion Index",
    "labor_utilization":        "Labor Utilization",
    "throughput_lines_per_min": "Throughput (lines/min)",
    "wave_balance_score":       "Wave Balance Score",
}

# ── Statistical helpers ────────────────────────────────────────────────────────

def cliffs_delta(x: np.ndarray, y: np.ndarray) -> float:
    """
    Cliff's delta nonparametric effect size.
    δ = (# pairs where x > y  −  # pairs where x < y) / (n_x × n_y)

    Interpretation thresholds (Romano et al., 2006):
        |δ| < 0.147  — negligible
        |δ| < 0.330  — small
        |δ| < 0.474  — medium
        |δ| ≥ 0.474  — large
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    n_x, n_y = len(x), len(y)
    if n_x == 0 or n_y == 0:
        return float("nan")
    # Vectorised comparison
    dominance = np.sign(x[:, None] - y[None, :])
    return float(dominance.sum()) / (n_x * n_y)


def delta_label(delta: float) -> str:
    """Return a textual label for |Cliff's delta|."""
    d = abs(delta)
    if d < 0.147:
        return "negligible"
    if d < 0.330:
        return "small"
    if d < 0.474:
        return "medium"
    return "large"


def bootstrap_ci(
    data: np.ndarray,
    stat_fn=np.mean,
    n_boot: int = 2_000,
    ci: float = 0.95,
    rng_seed: int = 42,
) -> tuple[float, float]:
    """
    Percentile bootstrap confidence interval for a univariate statistic.

    Returns (lower, upper) bounds.
    """
    rng = np.random.default_rng(rng_seed)
    data = np.asarray(data, dtype=float)
    n = len(data)
    if n < 2:
        return (float("nan"), float("nan"))
    boot_stats = [stat_fn(rng.choice(data, size=n, replace=True)) for _ in range(n_boot)]
    alpha = (1.0 - ci) / 2.0
    lo, hi = np.quantile(boot_stats, [alpha, 1 - alpha])
    return float(lo), float(hi)


def wilcoxon_test(x: np.ndarray, y: np.ndarray) -> dict[str, Any]:
    """
    Two-sample Wilcoxon signed-rank test on paired or unpaired arrays.

    Uses Mann-Whitney U (ranksum) when arrays have the same length,
    falling back gracefully if n < 2 or zero-variance data is detected.

    Returns dict: {W, p_value, cliff_delta, effect_label, significant}
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    delta = cliffs_delta(x, y)
    label = delta_label(delta)

    # Guard: degenerate data (zero variance — all reps identical)
    if np.std(x) == 0 and np.std(y) == 0 and np.mean(x) == np.mean(y):
        return {
            "W": float("nan"),
            "p_value": float("nan"),
            "cliff_delta": delta,
            "effect_label": label,
            "significant": False,
            "note": "degenerate: zero variance across replications",
        }

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            # Wilcoxon signed-rank requires equal-length paired arrays
            if len(x) == len(y):
                W, p = stats.wilcoxon(x, y, zero_method="wilcox", alternative="two-sided")
            else:
                W, p = stats.mannwhitneyu(x, y, alternative="two-sided")
    except ValueError as exc:
        return {
            "W": float("nan"),
            "p_value": float("nan"),
            "cliff_delta": delta,
            "effect_label": label,
            "significant": False,
            "note": str(exc),
        }

    return {
        "W": float(W),
        "p_value": float(p),
        "cliff_delta": delta,
        "effect_label": label,
        "significant": bool(p < 0.01),
    }


# ── Descriptive statistics ─────────────────────────────────────────────────────

def describe_condition(df_cond: pd.DataFrame) -> dict[str, Any]:
    """Compute mean, median, std, 95% CI for each metric in a condition subset."""
    row: dict[str, Any] = {"n": len(df_cond)}
    for m in METRICS:
        if m not in df_cond.columns:
            continue
        vals = df_cond[m].dropna().to_numpy()
        lo, hi = bootstrap_ci(vals)
        row[f"{m}_mean"]   = float(np.mean(vals))
        row[f"{m}_median"] = float(np.median(vals))
        row[f"{m}_std"]    = float(np.std(vals, ddof=1)) if len(vals) > 1 else 0.0
        row[f"{m}_ci95_lo"] = lo
        row[f"{m}_ci95_hi"] = hi
    return row


# ── Pct improvement ────────────────────────────────────────────────────────────

def pct_improvement(baseline: float, treatment: float, higher_is_better: bool = False) -> float:
    """
    Percentage improvement of treatment over baseline.
    For lower-is-better metrics (time, distance, congestion): positive = improvement.
    For higher-is-better metrics (utilization, throughput): positive = improvement.
    """
    if baseline == 0:
        return float("nan")
    if higher_is_better:
        return 100.0 * (treatment - baseline) / abs(baseline)
    else:
        return 100.0 * (baseline - treatment) / abs(baseline)


# ── RQ1 analysis ───────────────────────────────────────────────────────────────

def analyse_rq1(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    RQ1: fcfs_baseline, sequential, dtwo_joint.
    Primary comparison: dtwo_joint vs fcfs_baseline AND dtwo_joint vs sequential.
    Returns (metrics_df, stats_df).
    """
    conditions = ["fcfs_baseline", "sequential", "dtwo_joint"]
    condition_col = "condition"

    # ── Descriptive table ───────────────────────────────────────────────────
    desc_rows = []
    for cond in conditions:
        sub = df[df[condition_col] == cond]
        if sub.empty:
            print(f"  ⚠ RQ1 condition '{cond}' not found — skipping")
            continue
        row = {"condition": cond, **describe_condition(sub)}
        desc_rows.append(row)
    metrics_df = pd.DataFrame(desc_rows)

    # ── Pairwise statistics ─────────────────────────────────────────────────
    HIGHER_IS_BETTER = {"labor_utilization", "throughput_lines_per_min", "wave_balance_score"}
    pairs = [
        ("fcfs_baseline", "dtwo_joint",   "DTWO vs FCFS"),
        ("sequential",    "dtwo_joint",   "DTWO vs Sequential"),
        ("fcfs_baseline", "sequential",   "Sequential vs FCFS"),
    ]

    stat_rows = []
    for base_cond, treat_cond, label in pairs:
        base_df  = df[df[condition_col] == base_cond]
        treat_df = df[df[condition_col] == treat_cond]
        if base_df.empty or treat_df.empty:
            continue
        for m in METRICS:
            if m not in df.columns:
                continue
            base_vals  = base_df[m].dropna().to_numpy()
            treat_vals = treat_df[m].dropna().to_numpy()
            test = wilcoxon_test(base_vals, treat_vals)
            hib = m in HIGHER_IS_BETTER
            pct = pct_improvement(np.mean(base_vals), np.mean(treat_vals), higher_is_better=hib)
            stat_rows.append({
                "comparison":    label,
                "metric":        METRIC_LABELS.get(m, m),
                "baseline_mean": round(float(np.mean(base_vals)), 4),
                "treatment_mean": round(float(np.mean(treat_vals)), 4),
                "pct_improvement": round(pct, 2) if not np.isnan(pct) else "N/A",
                "W":             round(test["W"], 2) if not np.isnan(test.get("W", float("nan"))) else "N/A",
                "p_value":       f"{test['p_value']:.4f}" if not np.isnan(test.get("p_value", float("nan"))) else "N/A",
                "cliff_delta":   round(test["cliff_delta"], 4),
                "effect":        test["effect_label"],
                "significant":   "✓" if test["significant"] else "✗",
                "note":          test.get("note", ""),
            })
    stats_df = pd.DataFrame(stat_rows)
    return metrics_df, stats_df


# ── RQ2 analysis ───────────────────────────────────────────────────────────────

def analyse_rq2(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    RQ2: no_awareness, static_penalty, posthoc_penalty, ml_predictive.
    Primary comparison: ml_predictive vs each other condition.
    Returns (metrics_df, stats_df).
    """
    conditions = ["no_awareness", "static_penalty", "posthoc_penalty", "ml_predictive"]
    condition_col = "condition"
    HIGHER_IS_BETTER = {"labor_utilization", "throughput_lines_per_min", "wave_balance_score"}

    # ── Descriptive table ───────────────────────────────────────────────────
    desc_rows = []
    for cond in conditions:
        sub = df[df[condition_col] == cond]
        if sub.empty:
            print(f"  ⚠ RQ2 condition '{cond}' not found — skipping")
            continue
        row = {"condition": cond, **describe_condition(sub)}
        desc_rows.append(row)
    metrics_df = pd.DataFrame(desc_rows)

    # ── Pairwise statistics (ml_predictive vs others) ───────────────────────
    comparisons = [
        ("no_awareness",   "ml_predictive", "ML vs No-Awareness"),
        ("static_penalty", "ml_predictive", "ML vs Static"),
        ("posthoc_penalty","ml_predictive", "ML vs Post-hoc"),
    ]

    stat_rows = []
    for base_cond, treat_cond, label in comparisons:
        base_df  = df[df[condition_col] == base_cond]
        treat_df = df[df[condition_col] == treat_cond]
        if base_df.empty or treat_df.empty:
            continue
        for m in METRICS:
            if m not in df.columns:
                continue
            base_vals  = base_df[m].dropna().to_numpy()
            treat_vals = treat_df[m].dropna().to_numpy()
            test = wilcoxon_test(base_vals, treat_vals)
            hib = m in HIGHER_IS_BETTER
            pct = pct_improvement(np.mean(base_vals), np.mean(treat_vals), higher_is_better=hib)
            stat_rows.append({
                "comparison":     label,
                "metric":         METRIC_LABELS.get(m, m),
                "baseline_mean":  round(float(np.mean(base_vals)), 4),
                "treatment_mean": round(float(np.mean(treat_vals)), 4),
                "pct_improvement": round(pct, 2) if not np.isnan(pct) else "N/A",
                "W":              round(test["W"], 2) if not np.isnan(test.get("W", float("nan"))) else "N/A",
                "p_value":        f"{test['p_value']:.4f}" if not np.isnan(test.get("p_value", float("nan"))) else "N/A",
                "cliff_delta":    round(test["cliff_delta"], 4),
                "effect":         test["effect_label"],
                "significant":    "✓" if test["significant"] else "✗",
                "note":           test.get("note", ""),
            })
    stats_df = pd.DataFrame(stat_rows)
    return metrics_df, stats_df


# ── Markdown narrative ─────────────────────────────────────────────────────────

def build_markdown(
    rq1_metrics: pd.DataFrame,
    rq1_stats:   pd.DataFrame,
    rq2_metrics: pd.DataFrame,
    rq2_stats:   pd.DataFrame,
) -> str:
    """Generate rq1_rq2_summary.md in Elsevier EAAI / thesis style."""

    def fmt_row(r: pd.Series, col: str) -> str:
        v = r.get(col, "N/A")
        return str(v) if v != "N/A" else "—"

    lines: list[str] = []
    lines.append("# DTWO Experiment Results Summary")
    lines.append("")
    lines.append("> Auto-generated by `scripts/summarise_results.py` — do not edit manually.")
    lines.append(f"> n = 50 replications per condition | Significance threshold: p < 0.01")
    lines.append(f"> Effect sizes: Cliff's δ — negligible (<0.147) / small (<0.330) / medium (<0.474) / large (≥0.474)")
    lines.append("")

    # ── RQ1 ─────────────────────────────────────────────────────────────────
    lines.append("## RQ1 — Joint vs Sequential Optimization")
    lines.append("")
    lines.append("Three conditions: FCFS baseline, Sequential (batch-then-route), DTWO joint optimization.")
    lines.append("")

    # Descriptive means table
    lines.append("### Table 2.1 — Mean Metrics by Condition (n=50 replications per condition)")
    lines.append("")
    header_metrics = ["Fulfillment Time (s)", "Congestion Index", "Labor Utilization",
                      "Throughput (lines/min)", "Wave Balance Score"]
    col_map = {
        "Fulfillment Time (s)":     "fulfillment_time_s",
        "Congestion Index":         "congestion_index",
        "Labor Utilization":        "labor_utilization",
        "Throughput (lines/min)":   "throughput_lines_per_min",
        "Wave Balance Score":       "wave_balance_score",
    }
    header = "| Condition | " + " | ".join(header_metrics) + " |"
    sep    = "|" + "|".join(["---"] * (len(header_metrics) + 1)) + "|"
    lines.append(header)
    lines.append(sep)
    for _, row in rq1_metrics.iterrows():
        cells = [str(row["condition"])]
        for hm in header_metrics:
            col = col_map[hm] + "_mean"
            v = row.get(col, float("nan"))
            cells.append(f"{v:.3f}" if not (isinstance(v, float) and np.isnan(v)) else "—")
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")

    # Statistical comparison: DTWO vs Sequential
    lines.append("### Table 2.2 — RQ1 Pairwise Wilcoxon Signed-Rank Tests")
    lines.append("")
    if not rq1_stats.empty:
        lines.append("| Comparison | Metric | Baseline Mean | Treatment Mean | Δ% | W | p | Cliff's δ | Effect | Sig. |")
        lines.append("|---|---|---|---|---|---|---|---|---|---|")
        for _, row in rq1_stats.iterrows():
            lines.append(
                f"| {row['comparison']} | {row['metric']} | {row['baseline_mean']} | "
                f"{row['treatment_mean']} | {row['pct_improvement']}% | {row['W']} | "
                f"{row['p_value']} | {row['cliff_delta']} | {row['effect']} | {row['significant']} |"
            )
    else:
        lines.append("*No pairwise statistics computed — insufficient data.*")
    lines.append("")

    # Narrative
    lines.append("### Narrative")
    lines.append("")
    # Find DTWO vs FCFS fulfillment time improvement
    dtwo_vs_fcfs = rq1_stats[
        (rq1_stats["comparison"] == "DTWO vs FCFS") &
        (rq1_stats["metric"] == "Fulfillment Time (s)")
    ]
    if not dtwo_vs_fcfs.empty:
        r = dtwo_vs_fcfs.iloc[0]
        sig = "statistically significant" if r["significant"] == "✓" else "not statistically significant"
        lines.append(
            f"Experiments reveal that DTWO joint optimization achieves a "
            f"{r['pct_improvement']}% change in fulfillment time relative to the FCFS baseline "
            f"(W = {r['W']}, p = {r['p_value']}, Cliff's δ = {r['cliff_delta']}, "
            f"{r['effect']} effect; {sig} at p < 0.01)."
        )
    else:
        lines.append("*Narrative requires experimental data from the full simulation run.*")
    lines.append("")

    # ── RQ2 ─────────────────────────────────────────────────────────────────
    lines.append("## RQ2 — ML Congestion Predictor Impact (4-Condition Ablation)")
    lines.append("")
    lines.append("Four conditions: No Awareness, Static Penalty, Post-hoc Penalty, ML-Predictive (DTWO).")
    lines.append("")

    lines.append("### Table 3.1 — Mean Metrics by Condition (n=50 replications per condition)")
    lines.append("")
    header2 = ["Fulfillment Time (s)", "Congestion Index", "Labor Utilization",
               "Throughput (lines/min)", "Wave Balance Score"]
    header = "| Condition | " + " | ".join(header2) + " |"
    sep    = "|" + "|".join(["---"] * (len(header2) + 1)) + "|"
    lines.append(header)
    lines.append(sep)
    for _, row in rq2_metrics.iterrows():
        cells = [str(row["condition"])]
        for hm in header2:
            col = col_map[hm] + "_mean"
            v = row.get(col, float("nan"))
            cells.append(f"{v:.3f}" if not (isinstance(v, float) and np.isnan(v)) else "—")
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")

    lines.append("### Table 3.2 — RQ2 Pairwise Wilcoxon Signed-Rank Tests (ML vs Others)")
    lines.append("")
    if not rq2_stats.empty:
        lines.append("| Comparison | Metric | Baseline Mean | Treatment Mean | Δ% | W | p | Cliff's δ | Effect | Sig. |")
        lines.append("|---|---|---|---|---|---|---|---|---|---|")
        for _, row in rq2_stats.iterrows():
            lines.append(
                f"| {row['comparison']} | {row['metric']} | {row['baseline_mean']} | "
                f"{row['treatment_mean']} | {row['pct_improvement']}% | {row['W']} | "
                f"{row['p_value']} | {row['cliff_delta']} | {row['effect']} | {row['significant']} |"
            )
    else:
        lines.append("*No pairwise statistics computed — insufficient data.*")
    lines.append("")

    # Narrative for RQ2
    ml_vs_none = rq2_stats[
        (rq2_stats["comparison"] == "ML vs No-Awareness") &
        (rq2_stats["metric"] == "Congestion Index")
    ]
    if not ml_vs_none.empty:
        r = ml_vs_none.iloc[0]
        sig = "statistically significant" if r["significant"] == "✓" else "not statistically significant"
        lines.append("### Narrative")
        lines.append("")
        lines.append(
            f"The ablation study demonstrates that the ML-predictive strategy achieves a "
            f"{r['pct_improvement']}% change in congestion index relative to the no-awareness baseline "
            f"(W = {r['W']}, p = {r['p_value']}, Cliff's δ = {r['cliff_delta']}, "
            f"{r['effect']} effect; {sig} at p < 0.01)."
        )
    lines.append("")

    lines.append("---")
    lines.append("")
    lines.append("*For full experimental context and interpretation, see output/docs/S11_verification.md.*")

    return "\n".join(lines)


# ── Main ───────────────────────────────────────────────────────────────────────

def main() -> None:
    print("\n  DTWO Results Summariser")
    print("  " + "═" * 50)

    # ── Load data ────────────────────────────────────────────────────────────
    if not RQ1_CSV.exists():
        print(f"\n⚠  RQ1 CSV not found: {RQ1_CSV}")
        print("   Run scripts/run_rq1_joint.py first.")
        rq1_df = pd.DataFrame()
    else:
        rq1_df = pd.read_csv(RQ1_CSV)
        print(f"\n  RQ1: {len(rq1_df):,} rows loaded from {RQ1_CSV.name}")

    if not RQ2_CSV.exists():
        print(f"\n⚠  RQ2 CSV not found: {RQ2_CSV}")
        print("   Run scripts/run_rq2_ablation.py first.")
        rq2_df = pd.DataFrame()
    else:
        rq2_df = pd.read_csv(RQ2_CSV)
        print(f"  RQ2: {len(rq2_df):,} rows loaded from {RQ2_CSV.name}")

    # ── Analyse ──────────────────────────────────────────────────────────────
    rq1_metrics = pd.DataFrame()
    rq1_stats   = pd.DataFrame()
    rq2_metrics = pd.DataFrame()
    rq2_stats   = pd.DataFrame()

    if not rq1_df.empty:
        print("\n  Computing RQ1 statistics…")
        rq1_metrics, rq1_stats = analyse_rq1(rq1_df)

    if not rq2_df.empty:
        print("  Computing RQ2 statistics…")
        rq2_metrics, rq2_stats = analyse_rq2(rq2_df)

    # ── Detect degenerate data ────────────────────────────────────────────────
    if not rq1_df.empty:
        zero_var_cols = []
        for cond in rq1_df["condition"].unique():
            for m in METRICS:
                if m in rq1_df.columns:
                    sub = rq1_df[rq1_df["condition"] == cond][m]
                    if sub.std() == 0:
                        zero_var_cols.append(f"{cond}.{m}")
        if zero_var_cols:
            print(f"\n  ⚠  Degenerate data detected (zero variance across replications):")
            print(f"     {', '.join(zero_var_cols[:6])}{'…' if len(zero_var_cols) > 6 else ''}")
            print( "     Wilcoxon tests marked N/A. Re-run experiments with fixed warehouse_env.py.")

    # ── Write output CSVs ────────────────────────────────────────────────────
    _RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    rq1_metrics_path = _RESULTS_DIR / "rq1_table.csv"
    rq2_metrics_path = _RESULTS_DIR / "rq2_table.csv"
    rq1_stats_path   = _RESULTS_DIR / "rq1_stats.csv"
    rq2_stats_path   = _RESULTS_DIR / "rq2_stats.csv"
    summary_path     = _RESULTS_DIR / "rq1_rq2_summary.md"

    if not rq1_metrics.empty:
        rq1_metrics.to_csv(rq1_metrics_path, index=False)
        print(f"\n  ✓ RQ1 metrics table  → {rq1_metrics_path.name}")
    if not rq1_stats.empty:
        rq1_stats.to_csv(rq1_stats_path, index=False)
        print(f"  ✓ RQ1 statistics     → {rq1_stats_path.name}")
    if not rq2_metrics.empty:
        rq2_metrics.to_csv(rq2_metrics_path, index=False)
        print(f"  ✓ RQ2 metrics table  → {rq2_metrics_path.name}")
    if not rq2_stats.empty:
        rq2_stats.to_csv(rq2_stats_path, index=False)
        print(f"  ✓ RQ2 statistics     → {rq2_stats_path.name}")

    md = build_markdown(rq1_metrics, rq1_stats, rq2_metrics, rq2_stats)
    summary_path.write_text(md, encoding="utf-8")
    print(f"  ✓ Combined summary   → {summary_path.name}")
    print()

    # ── Console preview ──────────────────────────────────────────────────────
    if not rq1_stats.empty:
        print("  RQ1 Key Comparisons (DTWO joint vs baselines):")
        print("  " + "─" * 70)
        for _, row in rq1_stats[rq1_stats["comparison"].str.startswith("DTWO")].iterrows():
            print(
                f"  {row['comparison']:25s}  {row['metric']:28s}  "
                f"Δ={row['pct_improvement']}%  δ={row['cliff_delta']}  "
                f"[{row['effect']}]  {row['significant']}"
            )
        print()

    if not rq2_stats.empty:
        print("  RQ2 Key Comparisons (ML-predictive vs others):")
        print("  " + "─" * 70)
        for _, row in rq2_stats.iterrows():
            if row["metric"] in ["Congestion Index", "Fulfillment Time (s)"]:
                print(
                    f"  {row['comparison']:25s}  {row['metric']:28s}  "
                    f"Δ={row['pct_improvement']}%  δ={row['cliff_delta']}  "
                    f"[{row['effect']}]  {row['significant']}"
                )
        print()


if __name__ == "__main__":
    main()
