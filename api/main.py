from fastapi import FastAPI
import os

app = FastAPI(
    title="DTWO API",
    version="0.1.0",
    description="Digital-Twin Warehouse Optimization",
)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "dtwo-api",
        "version": "0.1.0",
        "stack": {
            "python": "3.12",
            "database": "postgresql 18.3",
            "driver": "psycopg 3.3.2",
            "orm": "sqlalchemy 2.0.49",
        },
    }
