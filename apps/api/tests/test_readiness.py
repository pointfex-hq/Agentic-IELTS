"""infra/asgi.py readiness probe (L-43)."""

import os
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from infra.asgi import HEADS, app, database_ready


def test_ready_when_migrated_to_head(migrated: None) -> None:
    assert HEADS
    assert database_ready(os.environ["DATABASE_URL"])
    response = TestClient(app).get("/ready")
    assert response.status_code == 200 and response.json() == {"status": "ok"}
    assert "X-Request-ID" in response.headers


def test_not_ready_without_migrations_or_database() -> None:
    url = make_url(os.environ["DATABASE_URL"])
    name = f"ready_{uuid4().hex}"
    admin = url.render_as_string(hide_password=False)
    with psycopg.connect(admin, autocommit=True) as connection:
        connection.execute(f'CREATE DATABASE "{name}"')
    try:
        assert not database_ready(url.set(database=name).render_as_string(hide_password=False))
    finally:
        with psycopg.connect(admin, autocommit=True) as connection:
            connection.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
    assert not database_ready("postgresql://nobody@127.0.0.1:1/none")
    assert not database_ready("")
