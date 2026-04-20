import logging
import time
import os

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("dtwo.simulation")


def main():
    db_host = os.getenv("POSTGRES_HOST", "db")
    db_port = os.getenv("POSTGRES_PORT", "5432")
    db_name = os.getenv("POSTGRES_DB", "dtwo")

    logger.info("DTWO Simulation Worker started")
    logger.info(f"Database: postgresql://{db_host}:{db_port}/{db_name}")
    logger.info("Waiting for tasks...")

    while True:
        time.sleep(60)


if __name__ == "__main__":
    main()
