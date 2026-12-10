import asyncio
from typing import Any

import httpx
from fastapi import FastAPI

from app.security import configure_security


def assert_public(node: Any, private_values: set[str]) -> None:
    if isinstance(node, dict):
        assert not {
            "correct_answer",
            "accepted_answers",
            "evidence",
            "distractor_note",
        }.intersection(node)
        for value in node.values():
            assert_public(value, private_values)
    elif isinstance(node, list):
        for value in node:
            assert_public(value, private_values)
    elif isinstance(node, str):
        assert not any(secret in node for secret in private_values)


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
            assert_public(limited.json(), {"PRIVATE_FIXTURE_ANSWER"})

    asyncio.run(exercise())
