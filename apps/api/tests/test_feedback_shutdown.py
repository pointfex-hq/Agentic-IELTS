"""Shutdown drops queued feedback jobs, in the app and in the deployed ASGI wrapper (L-29)."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.main as main
from app.main import create_app
from infra.asgi import app as deployed_app


@pytest.mark.parametrize(
    "service", [create_app(), deployed_app], ids=["create_app", "infra.asgi (deployed)"]
)
def test_shutdown_stops_feedback_jobs(service: FastAPI, monkeypatch: pytest.MonkeyPatch) -> None:
    """The image serves infra.asgi:app, which mounts the API; Starlette does not run a mounted
    app's lifespan, so the wrapper must run the shutdown itself."""
    calls: list[str] = []
    monkeypatch.setattr(main, "stop_feedback_jobs", lambda: calls.append("stopped"))

    with TestClient(service):
        assert calls == []

    assert calls == ["stopped"]
