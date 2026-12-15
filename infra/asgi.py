"""Staging ASGI entry point. Probe the database using the deployed migration set."""

import os
from pathlib import Path

import psycopg
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app.logging import request_log
from app.main import app as listening_api
from app.main import lifespan

# Starlette does not run a mounted app's lifespan, so the wrapper runs the API's shutdown.
app = FastAPI(openapi_url=None, lifespan=lifespan)
app.middleware("http")(request_log)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


ALEMBIC_INI = Path(__file__).resolve().parents[1] / "apps/api/alembic.ini"
HEADS = frozenset(ScriptDirectory.from_config(Config(str(ALEMBIC_INI))).get_heads())


def database_ready(url: str) -> bool:
    """Reachable within 3 s and migrated to exactly the heads shipped in this image."""
    if not url:
        return False  # never fall back to libpq defaults
    try:
        with psycopg.connect(url, connect_timeout=3) as connection:
            rows = connection.execute("SELECT version_num FROM alembic_version").fetchall()
    except psycopg.Error:
        return False
    return frozenset(row[0] for row in rows) == HEADS


@app.get("/ready")
def ready() -> JSONResponse:
    available = database_ready(os.environ.get("DATABASE_URL", ""))
    return JSONResponse(
        {"status": "ok" if available else "unavailable"}, status_code=200 if available else 503
    )


app.mount("/", listening_api)
