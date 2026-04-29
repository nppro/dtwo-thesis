FROM python:3.12-slim

WORKDIR /app

# gcc for C extensions (NOT libpq-dev — psycopg[binary] bundles its own libpq)
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

COPY simulation/ ./simulation/
COPY agents/ ./agents/
COPY db/ ./db/

CMD ["python", "-m", "simulation.worker"]
