"""Staging ASGI entry point. Probe the database using the deployed migration set."""

import subprocess

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app.logging import request_log
from app.main import app as listening_api

app = FastAPI(openapi_url=None)
app.middleware("http")(request_log)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready")
def ready() -> JSONResponse:
    try:
        result = subprocess.run(
            ["alembic", "-c", "apps/api/alembic.ini", "current", "--check-heads"],
            capture_output=True,
            timeout=4,
            check=False,
        )
        available = result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        available = False
    return JSONResponse(
        {"status": "ok" if available else "unavailable"}, status_code=200 if available else 503
    )


app.mount("/", listening_api)
