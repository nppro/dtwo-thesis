"""
DTWO — Typed application settings
===================================
Four environments and the env files they load (later file wins):

  local       .env → .env.local
              Scripts run directly on the host machine (POSTGRES_HOST=localhost).
              Default when neither ENV nor ENVIRONMENT is set in the shell.

  dev         .env → .env.dev → .env.local
              Docker dev stack (POSTGRES_HOST=db). Use inside the container or
              when running 'make dev' and connecting via Docker networking.

  staging     .env → .env.staging → .env.local
              Docker staging stack.

  production  .env → .env.production → .env.local
              Production deployment; secrets injected by the cloud provider.

Shell env vars always override file values. pydantic-settings reads the env
files above in order, then reads the shell environment on top.

The active environment is detected from the real shell *before* pydantic loads
any file, so the correct .env.{ENV} file is selected first.

Usage:
    from config import settings
    settings.database_url          # str
    settings.footwear_data_path    # Path  (ingest-time only)
    settings.model_path            # Path
    settings.nav_csv               # Path  (ingest-time only)

Module-level aliases (backward compatibility):
    from config import NAV_CSV, MODEL_PATH, OUTPUT_DIR
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_CODEBASE = Path(__file__).resolve().parent     # project/codebase/  |  /app/
_PROJECT  = _CODEBASE.parent                    # project/            |  /
_THESIS   = _PROJECT.parent                     # Thesis project/     |  /

# ── Detect environment before pydantic loads any file ────────────────────────
# Read ENV (docker-compose convention) or ENVIRONMENT from the real shell.
# "local" is the default: no export needed for scripts running on the host.
_VALID_ENVS = ("dev", "local", "staging", "production")
_env: str = (
    os.environ.get("ENV")
    or os.environ.get("ENVIRONMENT")
    or "local"
)
if _env not in _VALID_ENVS:
    _env = "local"

# Build the ordered list of env files for this environment.
# "local" skips the .env.local step because .env.local IS the env file.
# Every other environment still loads .env.local last so personal overrides win.
if _env == "local":
    _env_files: tuple[str, ...] = (".env", ".env.local")
else:
    _env_files = (".env", f".env.{_env}", ".env.local")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_env_files,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ── Environment tag ───────────────────────────────────────────────────────
    # Accepts ENVIRONMENT= (pydantic standard) or ENV= (docker-compose convention).
    environment: Literal["dev", "local", "staging", "production"] = Field(
        default=_env,
        validation_alias=AliasChoices("ENVIRONMENT", "ENV"),
    )

    # ── Database ──────────────────────────────────────────────────────────────
    # DATABASE_URL is optional here — if not set, it is computed from the
    # individual postgres_* fields by the validator below.
    # This means Docker containers get the correct URL (postgres_host=db)
    # even when env_file is missing, as long as POSTGRES_HOST is injected.
    database_url: str = Field(default="")
    postgres_user: str = "dtwo_dev"
    postgres_password: str = "dtwo_dev_password"
    postgres_db: str = "dtwo_dev"
    postgres_host: str = "localhost"   # overridden to "db" in Docker via env block
    postgres_port: int = 5432

    @model_validator(mode="after")
    def build_database_url(self) -> "Settings":
        """
        If DATABASE_URL is not in the *shell* environment, compute it from the
        individual postgres_* fields instead of using the value merged from env
        files.  This matters in Docker: the base compose file injects
        POSTGRES_HOST=db into the container environment while env files may
        carry a stale localhost URL.  Reading os.environ directly ensures the
        shell-level value always wins.
        """
        if not os.environ.get("DATABASE_URL"):
            self.database_url = (
                f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}"
                f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
            )
        return self

    # ── Application ───────────────────────────────────────────────────────────
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    log_level: str = "INFO"

    # ── Simulation ────────────────────────────────────────────────────────────
    simulation_seed: int = 42
    max_workers: int = 4

    # ── Data paths (ingest-time only — not needed at API/simulation runtime) ──
    # After S12, api and simulation services no longer receive these env vars.
    footwear_data_path: Path = _PROJECT / "datasets" / "footwear_warehouse"
    mixedpallet_data_path: Path = _PROJECT / "datasets" / "MixedPalletBoxes"

    # ── Model artefacts (always inside codebase/data/, volume-mounted) ────────
    model_dir: Path = _CODEBASE / "data" / "models"

    # ── Output (local experiment scripts only) ────────────────────────────────
    output_dir: Path = _THESIS / "output" / "results"

    # ── Computed properties (not env vars) ───────────────────────────────────
    @property
    def nav_csv(self) -> Path:
        """Path to Support_Points_Navigation.csv (ingest-time only)."""
        return self.footwear_data_path / "Support_Points_Navigation.csv"

    @property
    def model_path(self) -> Path:
        return self.model_dir / "gbt_predictor.pkl"

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


settings = Settings()

# ── Module-level aliases for backward compatibility ───────────────────────────
# Scripts that do `from config import NAV_CSV` continue to work unchanged.
NAV_CSV    = settings.nav_csv
MODEL_PATH = settings.model_path
OUTPUT_DIR = settings.output_dir
