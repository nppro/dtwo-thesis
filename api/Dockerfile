FROM python:3.12-slim

WORKDIR /app

# gcc for C extensions (NOT libpq-dev — psycopg[binary] bundles its own libpq)
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

COPY alembic.ini .
COPY alembic/ ./alembic/
COPY config.py .
COPY api/ ./api/
COPY agents/ ./agents/
COPY db/ ./db/
COPY simulation/ ./simulation/

EXPOSE 8000

CMD ["uvicorn", "api.main:app", \
    "--host", "0.0.0.0", \
    "--port", "8000"]
