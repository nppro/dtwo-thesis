"""
DTWO Congestion Predictor — S07
=================================
Gradient-Boosted Trees (GBT) classifier for per-aisle blocking probability.

Consumed downstream by:
    S08 — Order Batching: congestion penalty term in batching objective
    S09 — Picker Routing: edge-weight inflation on high-probability aisles

Inference contract
------------------
    predict_proba(aisle_features: dict) -> float in [0, 1]
    Latency target: < 0.2 ms per call (no DB queries inside the method)

Training
--------
    5-fold stratified cross-validation
    GridSearchCV over 54 hyperparameter combinations (3×3×3×2)
    Primary scoring: f1 | Secondary scoring: roc_auc
    Refits on full training set with best params after CV

Targets (tech-stack.md / thesis-overview.md)
--------------------------------------------
    F1 ≥ 0.80  |  AUC-ROC ≥ 0.90  |  mean inference latency < 0.2 ms

Usage example
-------------
    from pathlib import Path
    from agents.feature_engineering import build_feature_matrix
    from agents.congestion_predictor import CongestionPredictor
    from sklearn.model_selection import train_test_split

    X, y = build_feature_matrix(session)
    X_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=0.2,
                                               stratify=y, random_state=42)
    predictor = CongestionPredictor()
    cv_metrics = predictor.train(X_tr, y_tr)
    eval_metrics = predictor.evaluate(X_te, y_te)
    p = predictor.predict_proba({"occupancy": 1, "wave_size": 45, ...})
    predictor.save(Path("data/models/gbt_predictor.pkl"))
"""
from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
import shap
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.metrics import (
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import GridSearchCV, StratifiedKFold
from sklearn.utils.class_weight import compute_sample_weight

from agents.feature_engineering import EXPECTED_FEATURES

logger = logging.getLogger("dtwo.agents.congestion_predictor")

# ── Hyperparameter grid ───────────────────────────────────────────────────────
_PARAM_GRID: dict[str, list[Any]] = {
    "n_estimators":  [100, 200, 300],
    "max_depth":     [3, 5, 7],
    "learning_rate": [0.05, 0.1, 0.2],
    "subsample":     [0.8, 1.0],
}   # 3 × 3 × 3 × 2 = 54 combinations × 5 folds = 270 fits


class CongestionPredictor:
    """
    GBT-based per-aisle blocking probability predictor.

    Parameters
    ----------
    model_path : Path | None
        If provided and the file exists, the saved model is loaded immediately.
        Otherwise the predictor must be initialised via train() before
        predict_proba() can be called.
    """

    def __init__(self, model_path: Path | None = None) -> None:
        self._model: GradientBoostingClassifier | None = None
        self._feature_names: list[str] = list(EXPECTED_FEATURES)
        # decision_threshold: probability cut-off for hard 0/1 classification.
        # Default 0.5 (sklearn standard); overwritten by threshold optimisation
        # in train_predictor.py and persisted inside the .pkl dictionary payload.
        self.decision_threshold: float = 0.5

        if model_path is not None:
            model_path = Path(model_path)
            if model_path.exists():
                payload = joblib.load(model_path)
                if isinstance(payload, dict):
                    # New format (S11+): {"model", "feature_names", "decision_threshold"}
                    self._model             = payload["model"]
                    self._feature_names     = payload.get(
                        "feature_names", list(EXPECTED_FEATURES)
                    )
                    self.decision_threshold = float(
                        payload.get("decision_threshold", 0.5)
                    )
                    logger.info(
                        f"Model loaded from {model_path} "
                        f"[dict payload, threshold={self.decision_threshold:.4f}]"
                    )
                else:
                    # Backward compatibility: old .pkl is a bare GBT estimator
                    self._model = payload
                    logger.info(
                        f"Model loaded from {model_path} "
                        "(legacy format — decision_threshold defaults to 0.5)"
                    )
            else:
                logger.warning(
                    f"model_path={model_path} does not exist — "
                    "model not loaded; call train() before predict_proba()"
                )

    # ── Public interface ───────────────────────────────────────────────────────

    def train(
        self,
        X: pd.DataFrame,
        y: pd.Series,
    ) -> dict[str, Any]:
        """
        Train GBT with 5-fold stratified cross-validation and GridSearchCV.

        Scores both f1 (primary, used for refit) and roc_auc in a single
        GridSearchCV run.  After CV the best estimator is refitted on the
        full training set.

        Parameters
        ----------
        X : pd.DataFrame  — feature matrix (columns must include EXPECTED_FEATURES)
        y : pd.Series(int) — target labels: 0=not blocked, 1=blocked

        Returns
        -------
        dict with keys:
            best_params     : dict   — winning hyperparameter set
            cv_f1_mean      : float  — mean CV F1 over 5 folds
            cv_f1_std       : float  — std CV F1 over 5 folds
            cv_roc_auc_mean : float  — mean CV AUC-ROC over 5 folds
            cv_roc_auc_std  : float  — std CV AUC-ROC over 5 folds
        """

        X_val = self._validate_features(X)
        y_arr = np.array(y, dtype=int)

        n_combos = 1
        for v in _PARAM_GRID.values():
            n_combos *= len(v)

        # Compute per-sample weights to counter class imbalance.
        # class_weight="balanced" sets weight ∝ 1 / class_frequency,
        # so the minority class (blocked=1, ~17%) receives ~5× more weight
        # than the majority class.  This raises Recall without requiring SMOTE.
        sample_weights = compute_sample_weight(class_weight="balanced", y=y_arr)
        n_blocked   = int(y_arr.sum())
        n_total     = len(y_arr)
        logger.info(
            f"GridSearchCV: {n_total:,} samples | "
            f"blocked={n_blocked:,} ({n_blocked/n_total:.1%}) | "
            f"sample_weight='balanced' | "
            f"{n_combos} hyperparameter combinations | 5-fold stratified CV"
        )

        cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)

        grid_search = GridSearchCV(
            estimator=GradientBoostingClassifier(random_state=42),
            param_grid=_PARAM_GRID,
            scoring={"f1": "f1", "roc_auc": "roc_auc"},
            refit="f1",           # refit best model with F1-optimal params
            cv=cv,
            n_jobs=-1,
            return_train_score=False,
            verbose=1,
        )
        # Pass sample_weight to every fold's fit() call via GridSearchCV
        grid_search.fit(X_val.values, y_arr, sample_weight=sample_weights)

        self._model = grid_search.best_estimator_

        best_idx = grid_search.best_index_
        cv_res = grid_search.cv_results_

        result: dict[str, Any] = {
            "best_params":       grid_search.best_params_,
            "cv_f1_mean":        float(cv_res["mean_test_f1"][best_idx]),
            "cv_f1_std":         float(cv_res["std_test_f1"][best_idx]),
            "cv_roc_auc_mean":   float(cv_res["mean_test_roc_auc"][best_idx]),
            "cv_roc_auc_std":    float(cv_res["std_test_roc_auc"][best_idx]),
        }

        logger.info(
            f"Training complete | best={result['best_params']} | "
            f"CV F1={result['cv_f1_mean']:.4f}±{result['cv_f1_std']:.4f} | "
            f"CV AUC={result['cv_roc_auc_mean']:.4f}±{result['cv_roc_auc_std']:.4f}"
        )
        return result

    def evaluate(
        self,
        X: pd.DataFrame,
        y: pd.Series,
    ) -> dict[str, Any]:
        """
        Evaluate the trained model on a held-out test set.

        Also measures inference latency as the mean of 1,000 single-row
        predict_proba() calls on the first test sample.

        Parameters
        ----------
        X : pd.DataFrame  — test feature matrix
        y : pd.Series(int) — test labels

        Returns
        -------
        dict with keys:
            f1, roc_auc, precision, recall,
            confusion_matrix (list[list[int]]),
            latency_ms (mean ms over 1,000 single-row inferences)

        Targets
        -------
            f1 ≥ 0.80  |  roc_auc ≥ 0.90  |  latency_ms < 0.2
        """
        self._require_model()
        X_val = self._validate_features(X)
        y_true = np.array(y, dtype=int)

        y_proba: np.ndarray = self._model.predict_proba(     # type: ignore[union-attr]
            X_val.values
        )[:, 1]
        # Apply custom threshold instead of sklearn's hardcoded 0.5 so that
        # evaluate() reports metrics consistent with how predict() behaves at
        # deployment time after threshold optimisation.
        y_pred: np.ndarray = (y_proba >= self.decision_threshold).astype(int)

        # ── Inference latency: 1,000 single-row predict_proba calls ──────────
        sample_row = X_val.iloc[[0]].values
        latency_buf: list[float] = []
        for _ in range(1_000):
            t0 = time.perf_counter()
            self._model.predict_proba(sample_row)             # type: ignore[union-attr]
            latency_buf.append(time.perf_counter() - t0)
        latency_ms = float(np.mean(latency_buf)) * 1_000.0

        result: dict[str, Any] = {
            "f1":               float(f1_score(y_true, y_pred, zero_division=0)),
            "roc_auc":          float(roc_auc_score(y_true, y_proba)),
            "precision":        float(precision_score(y_true, y_pred, zero_division=0)),
            "recall":           float(recall_score(y_true, y_pred, zero_division=0)),
            "confusion_matrix": confusion_matrix(y_true, y_pred).tolist(),
            "latency_ms":       latency_ms,
        }

        logger.info(
            f"Evaluation | F1={result['f1']:.4f} | "
            f"AUC={result['roc_auc']:.4f} | "
            f"Precision={result['precision']:.4f} | "
            f"Recall={result['recall']:.4f} | "
            f"Latency={result['latency_ms']:.4f} ms"
        )
        return result

    def predict_proba(self, aisle_features: dict[str, Any]) -> float:
        """
        Single-row inference.  Latency target: < 0.2 ms (no DB queries inside).

        Parameters
        ----------
        aisle_features : dict
            Must contain exactly the keys listed in EXPECTED_FEATURES (7 keys).

        Returns
        -------
        float — blocking probability in [0, 1]
        """
        self._require_model()
        row = np.array(
            [[aisle_features[f] for f in self._feature_names]],
            dtype=float,
        )
        return float(self._model.predict_proba(row)[0, 1])   # type: ignore[union-attr]

    def predict(self, aisle_features: dict[str, Any]) -> int:
        """
        Single-row hard classification using the custom decision threshold.

        Applies self.decision_threshold to the output of predict_proba(),
        returning a definitive 0 (not blocked) or 1 (blocked).  Unlike
        sklearn's .predict(), this respects the F1-optimal threshold set
        during training rather than the default 0.5 cut-off.

        Parameters
        ----------
        aisle_features : dict
            Must contain exactly the keys listed in EXPECTED_FEATURES (7 keys).

        Returns
        -------
        int — 1 if blocking probability ≥ decision_threshold, else 0

        Latency target: < 0.2 ms (single predict_proba call + threshold check)
        """
        return int(self.predict_proba(aisle_features) >= self.decision_threshold)

    def explain(
        self,
        X: pd.DataFrame,
        n_samples: int = 500,
    ) -> pd.DataFrame:
        """
        Compute SHAP feature importances via shap.TreeExplainer.

        Parameters
        ----------
        X        : pd.DataFrame — feature matrix (any size; capped at n_samples)
        n_samples: int          — max rows to compute SHAP values on

        Returns
        -------
        pd.DataFrame with columns [feature, mean_abs_shap], sorted descending.
        Also prints a formatted importance table to stdout.
        """
        self._require_model()
        X_val = self._validate_features(X)
        sample = X_val.iloc[:n_samples] if len(X_val) > n_samples else X_val

        explainer = shap.TreeExplainer(self._model)
        shap_values = explainer.shap_values(sample.values)

        # GradientBoostingClassifier TreeExplainer may return list (binary case)
        # or a 2-D ndarray directly.
        if isinstance(shap_values, list):
            # Binary classification: shap_values[0]=neg class, [1]=pos class
            sv: np.ndarray = np.array(shap_values[1])
        else:
            sv = np.array(shap_values)

        # If 3-D (n_samples, n_features, n_classes), take positive class slice
        if sv.ndim == 3:
            sv = sv[:, :, 1]

        mean_abs: np.ndarray = np.abs(sv).mean(axis=0)

        importance_df = (
            pd.DataFrame(
                {"feature": self._feature_names, "mean_abs_shap": mean_abs}
            )
            .sort_values("mean_abs_shap", ascending=False)
            .reset_index(drop=True)
        )

        # Print formatted table
        print("\n  SHAP Feature Importance (mean |SHAP value|)")
        print("  " + "─" * 42)
        for _, row in importance_df.iterrows():
            print(f"  {row['feature']:<32}  {row['mean_abs_shap']:.6f}")
        print()

        return importance_df

    def save(self, model_path: Path) -> None:
        """
        Persist the trained model to disk via joblib.
        Creates parent directories if they do not exist.

        Parameters
        ----------
        model_path : Path — target file path (e.g., data/models/gbt_predictor.pkl)
        """
        self._require_model()
        model_path = Path(model_path)
        model_path.parent.mkdir(parents=True, exist_ok=True)
        # Package model + feature names + threshold into a single dict payload
        # so that the decision_threshold survives serialisation and is restored
        # automatically in __init__ when the .pkl is reloaded at inference time.
        payload: dict[str, Any] = {
            "model":              self._model,
            "feature_names":      self._feature_names,
            "decision_threshold": self.decision_threshold,
        }
        joblib.dump(payload, model_path)
        logger.info(
            f"Model saved to {model_path} "
            f"(threshold={self.decision_threshold:.4f}, "
            f"features={self._feature_names})"
        )

    # ── Private helpers ───────────────────────────────────────────────────────

    def _require_model(self) -> None:
        """Raise if the model has not yet been trained or loaded."""
        if self._model is None:
            raise RuntimeError(
                "Model is not initialised.  Call train() first, or "
                "provide a valid model_path to __init__()."
            )

    def _validate_features(self, X: pd.DataFrame) -> pd.DataFrame:
        """
        Validate that X contains all required feature columns.
        Returns a view with columns reordered to match EXPECTED_FEATURES.
        """
        missing = [f for f in self._feature_names if f not in X.columns]
        if missing:
            raise ValueError(
                f"Feature matrix is missing required columns: {missing}"
            )
        return X[self._feature_names]
