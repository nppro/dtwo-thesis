import os
import sys
import logging
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level="INFO",
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("dtwo.db.init")


def main():
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        logger.error("DATABASE_URL not set in environment")
        sys.exit(1)

    try:
        import psycopg

        # Convert SQLAlchemy URL scheme to native libpq URL
        # postgresql+psycopg://user:pass@host:port/db
        # → postgresql://user:pass@host:port/db
        conn_str = database_url.replace("postgresql+psycopg://", "postgresql://")

        conn = psycopg.connect(conn_str)
        conn.close()

        host = os.getenv("POSTGRES_HOST", "db")
        port = os.getenv("POSTGRES_PORT", "5432")
        db   = os.getenv("POSTGRES_DB", "dtwo")

        logger.info("PostgreSQL 18.3 connection successful")
        logger.info(f"Connected to: {host}:{port}/{db}")
        logger.info("Database ready — run 'alembic upgrade head' to apply schema")
        sys.exit(0)

    except Exception as e:
        logger.error(f"PostgreSQL connection failed: {e}")
        logger.error(
            "Ensure PostgreSQL 18.3 container is healthy before db_init starts"
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
