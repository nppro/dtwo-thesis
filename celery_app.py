"""
Celery application instance configuration.
This file is the entry point for the Celery worker.
"""
from celery import Celery

# The broker URL points to the Redis service in docker-compose.
# The result_backend stores task state and results.
app = Celery(
    "dtwo_tasks", broker="redis://redis:6379/0", backend="redis://redis:6379/0"
)
