FROM python:3.12-slim

WORKDIR /app

# gcc for C extensions (NOT libpq-dev — psycopg[binary] bundles its own libpq)
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY codebase/requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

COPY codebase/alembic.ini .
COPY codebase/alembic/ ./alembic/
COPY codebase/api/ ./api/
COPY codebase/agents/ ./agents/
COPY codebase/db/ ./db/
COPY codebase/simulation/ ./simulation/
COPY codebase/data/models/ ./api/data/models/
COPY datasets/ ./datasets/

EXPOSE 8000

CMD ["uvicorn", "api.main:app", \
    "--host", "0.0.0.0", \
    "--port", "8000"]
