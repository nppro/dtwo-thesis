"""
DTWO Database Initializer
==========================
Runs on container startup (db_init service in docker-compose).
1. Verifies PostgreSQL connectivity (with connect_timeout)
2. Applies all pending Alembic migrations (upgrade head)
3. Exits 0 on success, 1 on failure
"""
import os
import sys
import logging
import pathlib
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level="INFO",
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("dtwo.db.init")


def main() -> None:
    database_url = os.environ.get("DATABASE_URL", "")
    if not database_url:
        logger.error("DATABASE_URL not set")
        sys.exit(1)

    # Step 1 — connectivity check
    try:
        import psycopg
        conn_str = database_url.replace("postgresql+psycopg://",
                                        "postgresql://")
        conn = psycopg.connect(conn_str, connect_timeout=5)
        conn.close()
        host = os.getenv("POSTGRES_HOST", "db")
        port = os.getenv("POSTGRES_PORT", "5432")
        db   = os.getenv("POSTGRES_DB",   "dtwo")
        logger.info(f"PostgreSQL connection OK: {host}:{port}/{db}")
    except Exception as e:
        logger.error(f"PostgreSQL connection failed: {e}")
        sys.exit(1)

    # Step 2 — apply migrations
    try:
        from alembic.config import Config
        from alembic import command

        # Construct path to alembic.ini relative to this script's location
        # to avoid issues with the current working directory in Docker.
        project_root = pathlib.Path(__file__).parent.parent
        alembic_ini_path = project_root / "alembic.ini"
        alembic_cfg = Config(str(alembic_ini_path))
        logger.info("Applying Alembic migrations (upgrade head)...")
        command.upgrade(alembic_cfg, "head")
        logger.info("Migrations applied successfully")
    except Exception as e:
        logger.error(f"Migration failed: {e}")
        sys.exit(1)

    logger.info("Database ready")
    sys.exit(0)


if __name__ == "__main__":
    main()
