from logging.config import fileConfig
from sqlalchemy import engine_from_config, pool
from alembic import context

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# DATABASE_URL resolved by config.py (pydantic-settings, S12).
# Fallback to os.environ in case config.py is unavailable (e.g. db_init
# container that was built without config.py in the image layer).
import os as _os  # noqa: E402
try:
    from config import settings as _settings
    _database_url = _settings.database_url
except Exception:
    _database_url = _os.environ.get("DATABASE_URL", "")

if not _database_url:
    raise RuntimeError(
        "DATABASE_URL is not set. "
        "Export it in your shell or ensure config.py / .env file is present."
    )

# For Alembic (sync), ensure we use psycopg3 sync mode.
# SQLAlchemy 2.0 + psycopg3: postgresql+psycopg:// works for both sync and async.
config.set_main_option("sqlalchemy.url", _database_url)

from db import Base  # imports Base + registers all 12 models
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode (no live DB connection)."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode (live DB connection)."""
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
