# DTWO — Digital-Twin Warehouse Optimization

A simulation-in-the-loop framework that jointly optimizes order batching, picker routing,
and aisle congestion within a warehouse digital twin, validated across approximately
2,780 simulation runs on two public datasets. The DTWO framework integrates operations
research, discrete-event simulation (SimPy), graph theory (NetworkX), and machine
learning (gradient-boosted trees) into a single closed-loop decision cycle, targeting
the Engineering Applications of Artificial Intelligence journal (Elsevier, SCIE Q1).

## Stack

| Service    | Technology              | Port | Role                               |
|------------|-------------------------|------|------------------------------------|
| api        | FastAPI + Python 3.12   | 8000 | REST endpoints for simulation control |
| simulation | SimPy + Python 3.12     | —    | Discrete-event warehouse simulation   |
| db         | PostgreSQL 18.3         | 5432 | Primary data store (14-table schema)  |
| db_init    | Python 3.12             | —    | Schema bootstrap + connection verify  |
| frontend   | Node 20 + React 18      | 3000 | 3D warehouse visualization (Three.js) |
| pgadmin    | pgAdmin 4               | 5050 | DB admin UI (debug profile only)      |

## Database Driver

Uses **psycopg 3.3.2 [binary]** — unified sync/async driver with bundled libpq.
No asyncpg. No psycopg2. One URL works for sync SQLAlchemy, async SQLAlchemy,
and Alembic migrations:

```
postgresql+psycopg://user:password@host:5432/db
```

## Quick Start

```bash
git clone https://github.com/[username]/dtwo-thesis.git
cd dtwo-thesis/project/codebase
cp .env.example .env
# edit .env with your credentials
docker compose up -d db
# wait for db healthy (~15 s), then:
docker compose up
```

API docs available at: http://localhost:8000/docs
Health check: http://localhost:8000/health

## Debug Mode (pgAdmin)

```bash
docker compose --profile debug up
```

pgAdmin available at http://localhost:5050
Default login: `admin@dtwo.local` / `admin`

## Environment Management

All environment operations are managed through the `Makefile`. Run `make help` to see all available targets.

### Start an environment

```bash
make dev        # development  — http://localhost:8000  (API), :3000 (UI), :5432 (DB)
make staging    # staging      — http://localhost:8001  (API), :3001 (UI), :5433 (DB)
make prod       # production   — http://localhost:8002  (API), :3002 (UI), :5434 (DB)
```

### Stop an environment (data is preserved)

```bash
make dev-down
make staging-down
make prod-down
```

### Rebuild images without losing data

```bash
make dev        # re-runs --build; named volumes are untouched
```

### Reset an environment (deletes all data — requires confirmation)

```bash
make dev-reset
```

### Run two environments simultaneously

Each environment uses an isolated named volume (`dtwo_pgdata_dev`, `dtwo_pgdata_staging`,
`dtwo_pgdata_production`) and a separate Docker network (`dtwo_network_dev`, etc.).
All three can run side-by-side with no port, volume, or network conflicts.

### Inspect across environments

```bash
make status     # all running DTWO containers
make volumes    # all DTWO named volumes
```

### Default ports

| Environment | API  | Frontend | PostgreSQL | pgAdmin                          |
|-------------|------|----------|------------|----------------------------------|
| dev         | 8000 | 3000     | 5432       | 5050 (always on)                 |
| staging     | 8001 | 3001     | 5433       | 5051 (`make staging-pgadmin`)    |
| production  | 8002 | 3002     | 5434       | disabled                         |

### Data persistence guarantee

`docker-compose up --build` only rebuilds image layers — it **never** touches named volumes.
Data is destroyed only by a `*-reset` target, which prompts you to type `yes` first.
Never run `docker compose down -v` directly.

## Repository Structure

```
codebase/
├── api/                FastAPI application — routes, schemas, middleware
│   ├── routes/         Individual route modules per resource
│   └── middleware/     CORS, logging, error handling
├── agents/             Order batching and picker routing agent logic
├── simulation/         SimPy DES engine and warehouse environment
├── data/               CSV/Excel ingestion, parsing, validation utilities
│   ├── footwear_warehouse/   Primary dataset symlink / processed files
│   └── MixedPalletBoxes/     Secondary dataset symlink / processed files
├── db/                 SQLAlchemy models, Alembic migrations, init script
│   └── migrations/     Hand-written SQL migrations (if needed)
├── alembic/            Alembic migration framework
│   └── versions/       Auto-generated revision files
├── tests/              pytest test suite
│   ├── unit/           Unit tests (no DB required)
│   └── integration/    Integration tests (DB required)
├── scripts/            One-off utility scripts (not part of main app)
├── logs/               Runtime log files (git-ignored)
├── docker-compose.yml
├── requirements.txt
├── .env.example
└── README.md
```

## Datasets

- **Primary:** footwear-manufacturing warehouse dataset (de Assis et al., 2025)
  — 2,292 storage locations, 208 SKUs, 9,707 picking waves, 122,370 order lines
- **Secondary:** MixedPalletBoxes (Daios & Kostavelis, 2026)
  — synthetic box catalog for transferability experiments (RQ7)

Raw dataset files are stored in `project/datasets/` and are never modified.
Symlinks or copies for ingestion are placed under `data/` inside this directory.

## Citation

Paper citation will be added upon publication.
Thesis: "Digital-Twin Warehouse Optimization for Order Batching, Picker Routing,
and Congestion-Aware Fulfillment" — Nguyen Phuoc Pham, University of Europe for
Applied Sciences, 2026.
