# DTWO — Digital-Twin Warehouse Optimization

**Thesis:** Digital-Twin Warehouse Optimization for Order Batching, Picker Routing, and Congestion-Aware Fulfillment
**Author:** Nguyen Phuoc Pham — MSc Software Engineering, University of Europe for Applied Sciences
**Target Journal:** Engineering Applications of Artificial Intelligence (Elsevier, SCIE Q1, IF 8.0)

---

## Stack

| Component | Technology | Role |
|---|---|---|
| API Gateway | FastAPI · Python 3.11+ | REST endpoints for simulation control (port 8000) |
| Simulation Engine | SimPy | Discrete-event warehouse simulation (DES) |
| Graph Engine | NetworkX | Warehouse layout graph, shortest-path, travel-time matrix |
| ML Engine | scikit-learn (GBT) | Congestion predictor — per-aisle blocking probability |
| Data Store | PostgreSQL + SQLAlchemy ORM | 12-table normalized schema |
| Visualization | React 18 + Three.js | 3D warehouse view and congestion heatmaps (port 3000) |

Deployed as a Docker Compose stack on a single VM (no managed cloud services).

---

## Repository Structure

```
codebase/
├── api/          FastAPI application — routes, schemas, dependency injection
├── agents/       Batching and routing agent logic (seed-based + savings-based)
├── simulation/   SimPy simulation engine, warehouse environment, picker processes
├── data/         Data loading, preprocessing, and CSV ingestion utilities
├── db/           SQLAlchemy models, migrations, and database session management
└── tests/        Unit and integration tests (pytest)
```

---

## Quick Start

```bash
# 1. Build and start all services
docker compose up --build

# 2. Access the API
http://localhost:8000/docs

# 3. Access the visualization dashboard
http://localhost:3000
```

---

## Datasets

- **Primary:** footwear_warehouse — de Assis et al. (2025) — 2,292 locations, 208 SKUs, 9,700+ picking waves
- **Secondary:** MixedPalletBoxes — Daios & Kostavelis (2026) — synthetic benchmark for transferability testing

Raw dataset files are stored in `../datasets/` and are never modified.

---

## Research Questions

The system is designed to answer 7 research questions (RQ1–RQ7) covering joint optimization,
ablation study, layout sensitivity, wave-release strategy, sim-to-real fidelity,
computational scalability, and cross-warehouse transferability.

See `../../context/thesis-overview.md` for full RQ details.
