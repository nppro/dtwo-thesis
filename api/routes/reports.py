"""
API endpoints for triggering and monitoring report generation tasks.
"""
from celery.result import AsyncResult
from fastapi import APIRouter
from pydantic import BaseModel

from tasks import run_rq1_experiment, run_rq2_experiment

router = APIRouter(prefix="/reports", tags=["Reports"])


class Job(BaseModel):
    task_id: str
    status: str


class TaskStatus(BaseModel):
    task_id: str
    status: str
    result: str | None = None


@router.post("/rq1", status_code=202, response_model=Job)
def start_rq1_report(waves: int = 10, reps: int = 50):
    """Starts the RQ1 experiment as a background job."""
    task = run_rq1_experiment.delay(waves=waves, reps=reps)
    return {"task_id": task.id, "status": "pending"}


@router.post("/rq2", status_code=202, response_model=Job)
def start_rq2_report(waves: int = 10, reps: int = 50):
    """Starts the RQ2 experiment as a background job."""
    task = run_rq2_experiment.delay(waves=waves, reps=reps)
    return {"task_id": task.id, "status": "pending"}


@router.get("/status/{task_id}", response_model=TaskStatus)
def get_task_status(task_id: str):
    """Retrieves the status of a background task."""
    task_result = AsyncResult(task_id)
    return {
        "task_id": task_id,
        "status": task_result.status,
        "result": task_result.result,
    }