"""
Unit tests for config.py — Settings class and module-level aliases.

Tests:
  - Settings loads with defaults (no env file required)
  - module-level aliases NAV_CSV, MODEL_PATH, OUTPUT_DIR exist
  - settings.nav_csv property returns expected path
  - environment field accepts "dev", "local", "staging", "production"
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest


def test_settings_default_instantiation():
    """Settings() loads without error using defaults (no env file required)."""
    # Import here so any env-file parse errors surface as test failures
    from config import Settings
    s = Settings()
    assert s.database_url.startswith("postgresql+psycopg://")
    assert s.api_port == 8000
    assert s.simulation_seed == 42


def test_module_level_aliases_exist():
    """NAV_CSV, MODEL_PATH, OUTPUT_DIR module-level aliases are Path objects."""
    from config import MODEL_PATH, NAV_CSV, OUTPUT_DIR

    assert isinstance(NAV_CSV, Path), "NAV_CSV must be a Path"
    assert isinstance(MODEL_PATH, Path), "MODEL_PATH must be a Path"
    assert isinstance(OUTPUT_DIR, Path), "OUTPUT_DIR must be a Path"


def test_nav_csv_property_contains_expected_filename():
    """settings.nav_csv ends with Support_Points_Navigation.csv."""
    from config import settings

    assert settings.nav_csv.name == "Support_Points_Navigation.csv"


def test_model_path_property_contains_expected_filename():
    """settings.model_path ends with gbt_predictor.pkl."""
    from config import settings

    assert settings.model_path.name == "gbt_predictor.pkl"


def test_nav_csv_within_footwear_data_path():
    """settings.nav_csv is a child of settings.footwear_data_path."""
    from config import settings

    assert settings.nav_csv.parent == settings.footwear_data_path


def test_environment_field_accepts_all_valid_values():
    """Settings accepts all four valid environment strings."""
    from config import Settings

    for env in ("dev", "local", "staging", "production"):
        s = Settings(environment=env)
        assert s.environment == env


def test_is_production_flag():
    """is_production is True only for environment='production'."""
    from config import Settings

    assert Settings(environment="production").is_production is True
    assert Settings(environment="staging").is_production is False
    assert Settings(environment="dev").is_production is False


def test_settings_database_url_override(monkeypatch):
    """DATABASE_URL env var overrides the default database_url."""
    custom_url = "postgresql+psycopg://user:pass@myhost:5432/mydb"
    monkeypatch.setenv("DATABASE_URL", custom_url)

    from config import Settings
    s = Settings()
    assert s.database_url == custom_url
