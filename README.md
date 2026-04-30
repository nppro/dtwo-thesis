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

## Introduction

DTWO answers a research gap at the intersection of warehouse operations and artificial intelligence: existing systems optimise batching and routing in isolation, ignoring the aisle congestion that each decision creates. This framework closes that loop. A GBT congestion predictor (trained on discrete-event simulation output) annotates the warehouse graph with real-time blocking probabilities; the joint optimizer then selects batches *and* routes simultaneously, penalising paths likely to create aisle conflicts.

The result is a fully instrumented, reproducible research platform:

- **Digital twin** — a 2,336-node NetworkX graph mirrors the physical warehouse (2,292 storage locations + 44 navigation corridor waypoints), stored in PostgreSQL so the simulation is stateless at runtime.
- **Closed-loop ML** — congestion predictions feed back into routing decisions within the same wave cycle, not as a post-hoc analysis.
- **Full experiment pipeline** — raw CSVs → PostgreSQL → SimPy simulation → GBT training → RQ experiments → statistical results, all driven by numbered scripts and reproducible with a single make target.
- **Three-environment config** — `dev / staging / production` environments run in isolated Docker stacks with named volumes; no data is shared between environments.

The framework validates seven research questions (RQ1–RQ7) covering joint optimisation, congestion forecasting, scalability, and transferability, targeting the Engineering Applications of Artificial Intelligence journal (Elsevier, SCIE Q1).

---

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
Health check: http://localhost:8000/api/health/ping

## Data Pipeline — Step by Step

The pipeline runs **once per environment** (after the DB is healthy). Each step builds on the previous; the order matters.

### Prerequisites

```bash
# From project/codebase/ with venv active
cd project/codebase
source .venv/bin/activate        # or: python -m venv .venv && pip install -r requirements.txt
export DATABASE_URL="postgresql+psycopg://dtwo:dtwo_password@localhost:5432/dtwo"
# or: copy .env.local.example → .env.local and fill in your local DB URL
```

The Docker DB must be running (`make dev` or `docker compose up -d db`) before any script below.

---

### Step 1 — Apply schema migrations

```bash
alembic upgrade head
```

**What it does:** Runs all Alembic revisions in order, creating the 14-table schema (operators, products, storage_locations, picking_waves, order_lines, wave_assignments, aisle_segments, congestion_logs, simulation_runs, simulation_metrics, pick_events, nav_waypoints, …).

**Tables populated:** schema only — all tables are empty after this step.

---

### Step 2 — Ingest raw CSVs into PostgreSQL

```bash
python -m scripts.ingest \
    --data-dir ../../datasets/footwear_warehouse \
    --batch-size 500
```

Replace `../../datasets/footwear_warehouse` with the actual path to your dataset folder if different.

**What it does (5 passes in order):**

| Pass | Table(s) populated | Source CSV |
|------|--------------------|------------|
| 1 | `operators`, `products`, `storage_locations` | `Operators.csv`, `Products.csv`, `Storage_Locations_*.csv` |
| 2 | `customer_orders` | `Customer_Orders.csv` |
| 3 | `picking_waves` | `Picking_Waves.csv` |
| 4 | `order_lines`, `wave_assignments` | `Order_Lines.csv` |
| 5 | `nav_waypoints` | `Support_Points_Navigation.csv` |

After this step: ~2,292 storage locations, ~9,707 picking waves, ~122,370 order lines, 44 nav waypoints.

---

### Step 3 — Derive aisle topology

```bash
python -m scripts.populate_aisle_segments
```

**What it does:** Reads `storage_locations`, groups them by aisle label (e.g. `"A-14-11"` → `"A-14"`), computes bounding-box coordinates for each aisle, and writes one row per unique aisle into `aisle_segments`. Idempotent — safe to re-run.

**Tables populated:** `aisle_segments` (~143 rows derived from the footwear layout).

---

### Step 4 — Run smoke test (sanity check)

```bash
python -m scripts.run_smoke_test
# or test a specific wave:
python -m scripts.run_smoke_test --wave-number 1
```

**What it does:** Selects one picking wave, builds the warehouse graph (reading nav_waypoints from DB), forms FCFS batches, runs a single SimPy simulation, and asserts that PickEvents and SimulationMetrics are written to DB. Prints a results table on success.

**Tables populated:** one row in `simulation_runs`, six rows in `simulation_metrics`, N rows in `pick_events`.

If the smoke test passes, the full graph (2,336 nodes, 2,633 edges) and simulation stack are confirmed working.

---

### Step 5 — Generate GBT training data

```bash
python -m scripts.generate_training_data
```

**What it does:** Shuffles all picking waves (seed=42) and groups them into batches of 50 waves per simulation run, creating genuine aisle contention (20+ concurrent pickers). Runs FCFS + S-shape simulations across all batches, producing `congestion_logs` rows that capture per-aisle blocking events used as the GBT training target.

**Target:** ≥ 48,000 `congestion_logs` rows with ≥ 15% blocking rate.

**Wall-clock time:** ~20–40 minutes depending on CPU.

---

### Step 6 — Train the GBT congestion predictor

```bash
python -m scripts.train_predictor
```

**What it does:** Reads `congestion_logs` from DB, builds the feature matrix (via `agents/feature_engineering.py`), trains a GBT classifier, evaluates on a held-out test split, prints SHAP importance, and saves the model.

**Output:** `data/models/gbt_predictor.pkl` (loaded by the API at startup).

**Pass thresholds:** F1 ≥ 0.80 · AUC-ROC ≥ 0.90 · inference latency < 0.2 ms.

---

### Step 7 — Run RQ experiments

```bash
# RQ1 — Joint vs. sequential vs. FCFS baseline
python -m scripts.run_rq1_joint --waves 10 --reps 50

# RQ2 — Congestion-weight ablation
python -m scripts.run_rq2_ablation --waves 10 --reps 50
```

**What they do:** Run the full factorial experiment across conditions and replications, write results to `simulation_runs` and `simulation_metrics`, and save a CSV summary to `output/results/rq1_joint.csv` / `rq2_ablation.csv`. Statistical tests (Wilcoxon + Cliff's delta) are printed to stdout.

**Budget:** ~1,500 runs per RQ script; target < 25 minutes on a single CPU core.

---

### Full pipeline at a glance

```
alembic upgrade head
  → python -m scripts.ingest --data-dir <path>
    → python -m scripts.populate_aisle_segments
      → python -m scripts.run_smoke_test          # verify before heavy runs
        → python -m scripts.generate_training_data
          → python -m scripts.train_predictor
            → python -m scripts.run_rq1_joint
            → python -m scripts.run_rq2_ablation
```

All scripts read `DATABASE_URL` from the environment or `.env` / `.env.local`. No script modifies files under `project/datasets/`.

---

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
