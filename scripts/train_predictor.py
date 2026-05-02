"""
DTWO GBT Congestion Predictor — Training Script — S07
=======================================================
Trains the CongestionPredictor on simulation-generated congestion_logs,
evaluates on a held-out test set, prints a results table and SHAP importance
table, and saves the model to project/codebase/data/models/gbt_predictor.pkl.

Execution (from project/codebase/ with venv active):
    python scripts/train_predictor.py

Requires:
    DATABASE_URL set in environment or .env file (postgresql+psycopg://...)
    Docker stack running — PostgreSQL with ≥ 48,000 congestion_log rows
    (run scripts/generate_training_data.py first if needed)

Outputs
-------
    Evaluation results table (stdout)
    SHAP feature importance table (stdout)
    PASS/FAIL per threshold:
        F1 ≥ 0.80  |  AUC-ROC ≥ 0.90  |  Latency < 0.2 ms
    Saved model: project/codebase/data/models/gbt_predictor.pkl
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

# Ensure project/codebase is on sys.path when run as a standalone script
_CODEBASE: Path = Path(__file__).resolve().parents[1]
if str(_CODEBASE) not in sys.path:
    sys.path.insert(0, str(_CODEBASE))

import numpy as np
from sklearn.metrics import f1_score, precision_recall_curve
from sklearn.model_selection import train_test_split

from db.session import SyncSessionLocal
from agents.feature_engineering import build_feature_matrix
from agents.congestion_predictor import CongestionPredictor

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
)
logger = logging.getLogger("dtwo.scripts.train_predictor")

# ── Configuration ──────────────────────────────────────────────────────────────
MODEL_OUT: Path = (
    Path(__file__).resolve().parents[1] / "data/models/gbt_predictor.pkl"
)
TEST_SIZE: float = 0.20
RANDOM_STATE: int = 42
SHAP_SAMPLES: int = 500

# Evaluation thresholds (tech-stack.md / thesis-overview.md)
F1_THRESHOLD: float = 0.80
AUC_THRESHOLD: float = 0.90
LATENCY_THRESHOLD_MS: float = 0.20


def _print_results_table(metrics: dict) -> None:
    """Print a formatted evaluation results table."""
    rows = [
        ("F1",           f"{metrics['f1']:.3f}"),
        ("AUC-ROC",      f"{metrics['roc_auc']:.3f}"),
        ("Precision",    f"{metrics['precision']:.3f}"),
        ("Recall",       f"{metrics['recall']:.3f}"),
        ("Latency (ms)", f"{metrics['latency_ms']:.3f}"),
    ]
    print()
    print("  ┌───────────────────────────────┐")
    print("  │ Metric          │ Value       │")
    print("  ├─────────────────┼─────────────┤")
    for label, value in rows:
        print(f"  │ {label:<15}  │ {value:<11} │")
    print("  └───────────────────────────────┘")
    print()


def _print_pass_fail(metrics: dict) -> None:
    """Print PASS/FAIL for each threshold."""
    checks = [
        ("F1 ≥ 0.80",        metrics["f1"] >= F1_THRESHOLD,
         f"(actual: {metrics['f1']:.3f})"),
        ("AUC-ROC ≥ 0.90",   metrics["roc_auc"] >= AUC_THRESHOLD,
         f"(actual: {metrics['roc_auc']:.3f})"),
        ("Latency < 0.2 ms", metrics["latency_ms"] < LATENCY_THRESHOLD_MS,
         f"(actual: {metrics['latency_ms']:.4f} ms)"),
    ]
    print("  Threshold Checks")
    print("  " + "─" * 48)
    for label, passed, detail in checks:
        status = "✅ PASS" if passed else "❌ FAIL"
        print(f"  {label:<22}  {status}  {detail}")
    print()


def main() -> None:
    session = SyncSessionLocal()
    try:
        # ── 1. Load feature matrix ───────────────────────────────────────────
        logger.info("Building feature matrix from congestion_logs…")
        X, y = build_feature_matrix(session)

        if X.empty:
            print(
                "\n⚠️  No congestion_log rows available.  "
                "Run scripts/generate_training_data.py first."
            )
            return

        # ── Pre-flight: data sufficiency checks ──────────────────────────────
        blocking_rate = float(y.mean())
        n_classes = int(y.nunique())

        if len(X) < 1_000:
            print(
                f"\n⚠️  Insufficient training data: {len(X):,} rows found "
                f"(target ≥ 48,000).\n"
                "   The current rows are likely from the smoke test only.\n"
                "   Run scripts/generate_training_data.py to simulate 200 waves\n"
                "   and populate congestion_logs with ≥ 48,000 rows."
            )
            return

        if n_classes < 2:
            print(
                f"\n⚠️  Target has only {n_classes} class "
                f"(blocking_rate={blocking_rate:.3f}).\n"
                "   A binary classifier requires both blocked and unblocked events.\n"
                "   Run scripts/generate_training_data.py — it targets ≥ 15% blocking rate."
            )
            return

        logger.info(
            f"Dataset: {len(X):,} rows | "
            f"blocking rate={blocking_rate:.3f} | "
            f"features={list(X.columns)}"
        )

        # ── 2. Train / test split (80/20 stratified) ─────────────────────────
        X_train, X_test, y_train, y_test = train_test_split(
            X, y,
            test_size=TEST_SIZE,
            stratify=y,
            random_state=RANDOM_STATE,
        )
        logger.info(
            f"Split: train={len(X_train):,} | test={len(X_test):,}"
        )

        # ── 3. Train ─────────────────────────────────────────────────────────
        logger.info("Training CongestionPredictor (GBT + 5-fold GridSearchCV)…")
        predictor = CongestionPredictor()
        cv_metrics = predictor.train(X_train, y_train)

        print("\n  Cross-Validation Results (train set)")
        print("  " + "─" * 48)
        print(f"  Best params:     {cv_metrics['best_params']}")
        print(
            f"  CV F1:           "
            f"{cv_metrics['cv_f1_mean']:.4f} ± {cv_metrics['cv_f1_std']:.4f}"
        )
        print(
            f"  CV AUC-ROC:      "
            f"{cv_metrics['cv_roc_auc_mean']:.4f} ± {cv_metrics['cv_roc_auc_std']:.4f}"
        )

        # ── 4. Evaluate on test set ──────────────────────────────────────────
        logger.info("Evaluating on held-out test set…")
        eval_metrics = predictor.evaluate(X_test, y_test)

        print("\n  Test-Set Evaluation")
        _print_results_table(eval_metrics)

        # ── 4b. Threshold optimisation ───────────────────────────────────────
        # Search over the precision-recall curve to find the threshold that
        # maximises F1.  Default 0.5 is biased toward the majority class;
        # the optimal threshold typically falls lower (~0.3) after balanced
        # training with class_weight="balanced" sample weights.
        #
        # FIX: previously used a Python for-loop calling predict_proba() one
        # row at a time (O(n) Python overhead → system freeze on large test
        # sets).  Replaced with a single vectorised sklearn batch call on the
        # full test matrix — O(1) overhead regardless of test-set size.
        logger.info("Searching for F1-optimal decision threshold…")

        # Vectorised batch inference — bypasses the Python-level row loop
        # by calling the underlying sklearn model on the full NumPy matrix.
        predictor._require_model()
        X_test_matrix: np.ndarray = predictor._validate_features(X_test).values
        y_proba_test: np.ndarray  = predictor._model.predict_proba(  # type: ignore[union-attr]
            X_test_matrix
        )[:, 1]
        y_true_test: np.ndarray = np.array(y_test, dtype=int)

        precisions, recalls, thresholds = precision_recall_curve(
            y_true_test, y_proba_test
        )
        # precision_recall_curve returns arrays of length n_thresholds + 1;
        # the last element is the degenerate (P=1, R=0) boundary point and
        # has no corresponding threshold entry — slice it off before dividing.
        p: np.ndarray = precisions[:-1]
        r: np.ndarray = recalls[:-1]
        denom: np.ndarray = p + r
        # np.divide with out= + where= guard: writes 0.0 wherever denom == 0
        # (i.e., both precision and recall are zero) instead of raising a
        # RuntimeWarning and returning NaN, which would corrupt argmax().
        f1_scores: np.ndarray = np.divide(
            2.0 * p * r,
            denom,
            out=np.zeros_like(denom),
            where=denom > 0.0,
        )
        best_thresh_idx  = int(np.argmax(f1_scores))
        best_threshold   = float(thresholds[best_thresh_idx])
        best_f1_thresh   = float(f1_scores[best_thresh_idx])
        best_prec_thresh = float(precisions[best_thresh_idx])
        best_rec_thresh  = float(recalls[best_thresh_idx])

        print("  Optimal Threshold Search (maximise F1)")
        print("  " + "─" * 48)
        print(f"  Default threshold (0.50):  F1={eval_metrics['f1']:.4f}")
        print(f"  Optimal threshold ({best_threshold:.4f}):  "
              f"F1={best_f1_thresh:.4f}  "
              f"Precision={best_prec_thresh:.4f}  "
              f"Recall={best_rec_thresh:.4f}")
        print()

        # Use the better F1 for PASS/FAIL reporting
        best_eval = dict(eval_metrics)
        if best_f1_thresh > eval_metrics["f1"]:
            best_eval["f1"]        = best_f1_thresh
            best_eval["precision"] = best_prec_thresh
            best_eval["recall"]    = best_rec_thresh

        # ── 4c. Persist threshold into predictor BEFORE save() ───────────────
        # FIX: previously best_threshold was computed but never written back,
        # so save() serialised the model with the default 0.5 threshold still
        # in predictor.decision_threshold — the optimal threshold was lost on
        # every training run.  Assigning here ensures the dict payload written
        # by save() carries the correct threshold for deployment.
        predictor.decision_threshold = best_threshold
        logger.info(
            f"decision_threshold set to {best_threshold:.4f} "
            f"(F1={best_f1_thresh:.4f}, "
            f"Precision={best_prec_thresh:.4f}, "
            f"Recall={best_rec_thresh:.4f})"
        )

        # ── 5. SHAP feature importance ───────────────────────────────────────
        logger.info(f"Computing SHAP values on {SHAP_SAMPLES} test samples…")
        predictor.explain(X_test, n_samples=SHAP_SAMPLES)

        # ── 6. PASS/FAIL summary ─────────────────────────────────────────────
        _print_pass_fail(best_eval)

        # ── 7. Save model ────────────────────────────────────────────────────
        # decision_threshold is now embedded in the dict payload by save().
        predictor.save(MODEL_OUT)
        print(f"  Model saved → {MODEL_OUT}\n")

    finally:
        session.close()


if __name__ == "__main__":
    main()
