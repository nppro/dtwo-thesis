FROM python:3.12-slim

WORKDIR /app

# psycopg[binary] needs no build tools — libpq is bundled in the wheel
# Minimal apt layer: only update to get security patches
RUN apt-get update \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

COPY alembic.ini .
COPY alembic/ ./alembic/
COPY config.py .
COPY db/ ./db/

CMD ["python", "db/init_db.py"]
