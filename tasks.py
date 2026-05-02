"""
Celery background tasks. Each task corresponds to a long-running script.
"""
from __future__ import annotations

from celery_app import app

# We will refactor the scripts to make their main functions importable
from scripts.run_rq1_joint import main as run_rq1
from scripts.run_rq2_ablation import main as run_rq2


@app.task(name="tasks.run_rq1_experiment")
def run_rq1_experiment(waves: int, reps: int) -> str:
    """Celery task to run the RQ1 experiment."""
    return run_rq1(n_waves=waves, n_reps=reps)


@app.task(name="tasks.run_rq2_experiment")
def run_rq2_experiment(waves: int, reps: int) -> str:
    """Celery task to run the RQ2 experiment."""
    return run_rq2(n_waves=waves, n_reps=reps)
