"""
DTWO Unit Tests — CongestionPredictor + build_feature_matrix — S07
====================================================================
Run from project/codebase/ with:
    pytest tests/unit/test_congestion_predictor.py -v

Tests
-----
1. test_predict_proba_returns_float_in_0_1
   — predict_proba output is a float in [0.0, 1.0]
2. test_predict_proba_latency_under_200us
   — 1,000 single-row calls have mean latency < 0.2 ms
3. test_feature_matrix_columns
   — build_feature_matrix returns X with exactly EXPECTED_FEATURES columns
4. test_train_returns_required_keys
   — train() dict contains best_params, cv_f1_mean, cv_roc_auc_mean
5. test_save_and_load_roundtrip
   — save + reload yields identical predict_proba output
"""
from __future__ import annotations

import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest
from sklearn.datasets import make_classification
from sklearn.ensemble import GradientBoostingClassifier

# Add project/codebase to path so imports work from the tests directory
import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from agents.congestion_predictor import CongestionPredictor, _PARAM_GRID
from agents.feature_engineering import EXPECTED_FEATURES


# ── Helpers ────────────────────────────────────────────────────────────────────

def _make_synthetic_data(
    n_samples: int = 300, random_state: int = 42
) -> tuple[pd.DataFrame, pd.Series]:
    """Return synthetic (X, y) with all 7 DTWO training feature columns.

    `occupancy` is recorded as (users + queue) at picker departure time
    (not at aisle arrival), so it is a genuine non-leaky feature.
    EXPECTED_FEATURES has 7 items.
    """
    n_features = len(EXPECTED_FEATURES)   # 7 — derives automatically from spec
    X_arr, y_arr = make_classification(
        n_samples=n_samples,
        n_features=n_features,
        n_informative=5,
        n_redundant=2,
        weights=[0.83, 0.17],   # mirrors real blocking rate (~17%)
        random_state=random_state,
    )
    X = pd.DataFrame(X_arr, columns=EXPECTED_FEATURES)
    y = pd.Series(y_arr, name="was_blocked")
    return X, y


def _train_minimal(predictor: CongestionPredictor, n: int = 300) -> None:
    """Fit a GBT directly on predictor._model (bypasses GridSearchCV for speed)."""
    X, y = _make_synthetic_data(n)
    predictor._model = GradientBoostingClassifier(
        n_estimators=50, max_depth=3, random_state=42
    )
    predictor._model.fit(X.values, y.values)


def _sample_features(X: pd.DataFrame, row: int = 0) -> dict:
    """Return a single-row feature dict for predict_proba()."""
    return {k: float(X.iloc[row][k]) for k in EXPECTED_FEATURES}


# ── Tests ──────────────────────────────────────────────────────────────────────

class TestPredictProba:
    """Tests for the predict_proba() single-row inference method."""

    def test_predict_proba_returns_float_in_0_1(self):
        """
        predict_proba must return a float in [0.0, 1.0] when called with
        valid features.  Trained on sklearn make_classification synthetic data.
        """
        X, y = _make_synthetic_data()
        predictor = CongestionPredictor()
        predictor._model = GradientBoostingClassifier(
            n_estimators=100, max_depth=3, random_state=42
        )
        predictor._model.fit(X.values, y.values)

        sample = _sample_features(X, row=0)
        result = predictor.predict_proba(sample)

        assert isinstance(result, float), (
            f"predict_proba must return float, got {type(result)}"
        )
        assert 0.0 <= result <= 1.0, (
            f"Blocking probability {result} is outside [0.0, 1.0]"
        )

    def test_predict_proba_latency_under_200us(self):
        """
        Mean latency of 1,000 single-row predict_proba() calls must be < 0.2 ms.
        Model is initialised directly (not via GridSearchCV) to isolate inference.
        """
        X, _ = _make_synthetic_data(n_samples=400, random_state=7)
        predictor = CongestionPredictor()
        _train_minimal(predictor, n=400)

        sample = _sample_features(X, row=0)

        latencies: list[float] = []
        for _ in range(1_000):
            t0 = time.perf_counter()
            predictor.predict_proba(sample)
            latencies.append(time.perf_counter() - t0)

        mean_ms = float(np.mean(latencies)) * 1_000.0

        assert mean_ms < 0.2, (
            f"Mean inference latency {mean_ms:.4f} ms exceeds target of 0.2 ms. "
            "Ensure predict_proba() contains no DB queries or heavy computation."
        )


class TestFeatureMatrix:
    """Tests for feature_engineering.build_feature_matrix()."""

    def test_feature_matrix_columns(self):
        """
        build_feature_matrix must return X with exactly EXPECTED_FEATURES columns
        in the correct order.  Database queries are mocked via _read_sql.
        """
        from agents.feature_engineering import build_feature_matrix

        n = 30
        rng = np.random.default_rng(0)

        # Synthetic base DataFrame (return value of first _read_sql call)
        base_df = pd.DataFrame({
            "log_id":              range(n),
            "simulation_run_id":   [1] * n,
            "time_since_release_s": rng.uniform(0, 300, n),
            "occupancy":           rng.integers(0, 3, n),
            "was_blocked":         rng.integers(0, 2, n).astype(bool),
            "aisle_label":         ["A-14"] * n,
            "x_start_cm":          [100.0] * n,
            "x_end_cm":            [150.0] * n,
            "condition_label":     ["wave_1"] * n,
        })

        wave_size_df = pd.DataFrame({
            "wave_id":   [1],
            "wave_size": [20],
        })

        sku_df = pd.DataFrame({
            "original_location": ["A-14-001"],
            "distinct_products":  [5],
        })

        loc_df = pd.DataFrame({
            "original_location": ["A-14-001", "A-14-002", "A-14-003"],
        })

        mock_session = MagicMock()

        # Patch _read_sql to return the synthetic DataFrames in call order
        call_count: list[int] = [0]
        side_effect_dfs = [base_df, wave_size_df, sku_df, loc_df]

        def mock_read_sql(_session, _sql_str: str) -> pd.DataFrame:
            idx = call_count[0]
            call_count[0] += 1
            if idx < len(side_effect_dfs):
                return side_effect_dfs[idx]
            return pd.DataFrame()  # fallback for any extra calls

        with patch("agents.feature_engineering._read_sql", side_effect=mock_read_sql):
            X, y = build_feature_matrix(mock_session)

        assert list(X.columns) == EXPECTED_FEATURES, (
            f"X.columns mismatch:\n  expected={EXPECTED_FEATURES}\n  got={list(X.columns)}"
        )
        assert len(X) == n
        assert len(y) == n
        assert y.dtype in (int, np.int32, np.int64, "int64")


class TestTraining:
    """Tests for CongestionPredictor.train()."""

    def test_train_returns_required_keys(self):
        """
        train() must return a dict containing at least:
            best_params, cv_f1_mean, cv_roc_auc_mean
        Tested on 200-row synthetic data with a reduced param grid for speed.
        """
        import agents.congestion_predictor as cp_module

        X, y = _make_synthetic_data(n_samples=200)

        # Temporarily swap param grid for a single-combination grid (5 fits vs 270)
        original_grid = cp_module._PARAM_GRID
        cp_module._PARAM_GRID = {
            "n_estimators":  [50],
            "max_depth":     [3],
            "learning_rate": [0.1],
            "subsample":     [1.0],
        }

        try:
            predictor = CongestionPredictor()
            result = predictor.train(X, y)
        finally:
            cp_module._PARAM_GRID = original_grid

        required_keys = ["best_params", "cv_f1_mean", "cv_roc_auc_mean"]
        for key in required_keys:
            assert key in result, (
                f"train() result missing required key '{key}'. "
                f"Got keys: {list(result.keys())}"
            )

        # Sanity-check value ranges
        assert 0.0 <= result["cv_f1_mean"] <= 1.0
        assert 0.0 <= result["cv_roc_auc_mean"] <= 1.0
        assert isinstance(result["best_params"], dict)


class TestPersistence:
    """Tests for CongestionPredictor.save() / load roundtrip."""

    def test_save_and_load_roundtrip(self, tmp_path: Path):
        """
        After training, saving to disk, and loading via a new CongestionPredictor
        instance, predict_proba must return the same value as the original model.
        """
        X, y = _make_synthetic_data(n_samples=200)
        sample = _sample_features(X, row=5)

        # Train original predictor
        predictor = CongestionPredictor()
        _train_minimal(predictor)
        p_original = predictor.predict_proba(sample)

        # Save to a temporary file
        model_path = tmp_path / "model.pkl"
        predictor.save(model_path)
        assert model_path.exists(), "save() must create the model file"

        # Load into a fresh predictor instance
        loaded = CongestionPredictor(model_path=model_path)
        p_loaded = loaded.predict_proba(sample)

        assert abs(p_original - p_loaded) < 1e-10, (
            f"predict_proba after load ({p_loaded}) differs from original "
            f"({p_original}) — joblib roundtrip is not exact"
        )
