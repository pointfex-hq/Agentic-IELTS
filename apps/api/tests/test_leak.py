import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers.audio import audio_signer
from app.schemas.http import SignedAudio
from app.security import configure_security

from .conftest import SeededTest, as_user, assert_no_private_data


def test_login_limits_and_headers() -> None:
    app = FastAPI()
    configure_security(app, ["https://web.example"], limit=1)

    @app.post("/api/v1/auth/login")
    def login() -> dict[str, bool]:
        return {"ok": True}

    async def exercise() -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://example"
        ) as client:
            first = await client.post("/api/v1/auth/login")
            assert first.status_code == 200
            limited = await client.post("/api/v1/auth/login")
            assert limited.status_code == 429 and limited.json()["error"]["code"] == "rate_limited"
            assert limited.headers["X-Content-Type-Options"] == "nosniff"
            assert "max-age" in limited.headers["Strict-Transport-Security"]
            assert_no_private_data(limited.json(), {"PRIVATE_FIXTURE_ANSWER"})

    asyncio.run(exercise())


def test_learner_responses(
    client: TestClient, make_user: Callable[[], UUID], make_test: Callable[..., SeededTest]
) -> None:
    test = make_test()
    headers = as_user(make_user())

    def check(response: httpx.Response, status: int = 200) -> Any:
        assert response.status_code == status, response.text
        assert_no_private_data(response.json(), test.private_values)
        return response.json()

    root = "/api/v1"
    check(client.get(root + "/tests", headers=headers))
    check(client.get(f"{root}/tests/{test.id}", headers=headers))
    started = check(
        client.post(
            root + "/attempts", json={"test_id": str(test.id), "mode": "exam"}, headers=headers
        )
    )
    path = f"{root}/attempts/{started['id']}"
    check(client.get(path, headers=headers))
    check(client.post(path + "/sections/1/start", headers=headers))
    signed = SignedAudio(url="https://audio.example/fixture", expires_at=datetime.now(UTC))
    cast(FastAPI, client.app).dependency_overrides[audio_signer] = lambda: lambda key: signed
    check(client.get(path + "/sections/1/audio", headers=headers))
    check(client.get(path + "/sections/1/audio", headers=headers), 403)
    q = str(test.questions[1][0])
    response = {"response": {"text": "fixture response"}}
    check(client.put(path + "/answers/" + q, json=response, headers=headers))
    check(
        client.put(
            path + "/answers", json={"answers": [{"question_id": q, **response}]}, headers=headers
        )
    )
    check(client.get(path, headers=as_user(make_user())), 403)
    check(
        client.put(
            path + "/answers/" + q, json={"response": {"choice": "invalid"}}, headers=headers
        ),
        422,
    )
    check(client.get(path, headers=headers))


def test_submit_limit_is_per_user(client: TestClient, make_user: Callable[[], UUID]) -> None:
    path = f"/api/v1/attempts/{uuid4()}/submit"
    first = as_user(make_user())
    for _ in range(10):
        assert client.post(path, headers=first).status_code != 429
    assert client.post(path, headers=first).json()["error"]["code"] == "rate_limited"
    assert client.post(path, headers=as_user(make_user())).status_code != 429


def test_auth_limits_behind_tls_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.main import create_app

    monkeypatch.setenv("TRUSTED_PROXIES", "192.0.2.10")
    for peer, trusted in (("192.0.2.10", True), ("192.0.2.11", False)):
        app = create_app()
        with TestClient(app, client=(peer, 1234)) as client:

            def login(addr: str) -> httpx.Response:
                return cast(
                    httpx.Response,
                    client.post(
                        "/api/v1/auth/login",
                        json={"email": "demo@example.test", "password": "fixture"},
                        headers={"X-Forwarded-For": addr, "X-Forwarded-Proto": "https"},
                    ),
                )

            for _ in range(10):
                reply = login("198.51.100.1")
                assert reply.status_code != 429
                assert ("strict-transport-security" in reply.headers) == trusted
            assert login("198.51.100.1").status_code == 429
            assert (login("198.51.100.2").status_code != 429) == trusted
