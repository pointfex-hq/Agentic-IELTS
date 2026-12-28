import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, cast
from unittest.mock import Mock
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.deps import Cursor
from app.routers.audio import audio_signer
from app.routers.results import feedback_queue
from app.schemas.http import SignedAudio
from app.security import configure_security

from .conftest import (
    PRIVATE_KEYS,
    Clock,
    HttpResponse,
    SeededReadingTest,
    SeededTest,
    as_user,
    assert_no_private_data,
    seed_reading_test,
)

EXAM_TYPES = ("academic", "general")
MODES = ("exam", "practice")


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

    def check(response: HttpResponse, status: int = 200) -> Any:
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

            def login(addr: str) -> HttpResponse:
                response: HttpResponse = client.post(
                    "/api/v1/auth/login",
                    json={"email": "demo@example.test", "password": "fixture"},
                    headers={"X-Forwarded-For": addr, "X-Forwarded-Proto": "https"},
                )
                return response

            for _ in range(10):
                reply = login("198.51.100.1")
                assert reply.status_code != 429
                assert ("strict-transport-security" in reply.headers) == trusted
            assert login("198.51.100.1").status_code == 429
            assert (login("198.51.100.2").status_code != 429) == trusted


# ------------------------------------------------------------------ Reading (R-12, §R6, §R12)


def without_passage_texts(node: object) -> object:
    """Drop ``passage.texts``: the only place where an evidence quote may appear."""
    if isinstance(node, dict):
        return {k: without_passage_texts(v) for k, v in node.items() if k != "texts"}
    if isinstance(node, list):
        return [without_passage_texts(v) for v in node]
    return node


def stub_services(client: TestClient) -> None:
    """No feedback jobs, and a signer that works, so only the rules can refuse audio."""
    signed = SignedAudio(url="https://audio.example/fixture", expires_at=datetime.now(UTC))
    overrides = cast(FastAPI, client.app).dependency_overrides
    overrides[feedback_queue] = lambda: Mock()
    overrides[audio_signer] = lambda: lambda key: signed


def start_attempt(client: TestClient, test: SeededTest, user: UUID, mode: str) -> dict[str, Any]:
    response = client.post(
        "/api/v1/attempts", json={"test_id": str(test.id), "mode": mode}, headers=as_user(user)
    )
    assert response.status_code == 200, response.text
    state: dict[str, Any] = response.json()
    return state


def reading_answers(test: SeededReadingTest) -> dict[str, Any]:
    return {
        "answers": [
            {"question_id": str(question_id), "response": response}
            for question_id, response in test.wrong_responses.items()
        ]
    }


def test_reading_fixtures_cover_all_question_types(db: Cursor) -> None:
    ids = [seed_reading_test(db, exam_type).id for exam_type in EXAM_TYPES]
    db.execute(
        """SELECT count(DISTINCT g.type)::int AS types FROM question_groups g
        JOIN sections s ON s.id = g.section_id WHERE s.test_id = ANY(%s)""",
        (ids,),
    )
    assert db.fetchone() == {"types": 16}


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("exam_type", EXAM_TYPES)
def test_reading_responses_hide_private_data_until_submit(
    client: TestClient, db: Cursor, make_user: Callable[[], UUID], exam_type: str, mode: str
) -> None:
    test = seed_reading_test(db, exam_type)
    headers = as_user(make_user())
    stub_services(client)

    def check(response: HttpResponse, status: int = 200, code: str | None = None) -> Any:
        assert response.status_code == status, response.text
        body = response.json()
        assert_no_private_data(body, test.private_values)
        assert_no_private_data(without_passage_texts(body), test.evidence_quotes)
        if code is not None:
            assert body["error"]["code"] == code
        return body

    root = "/api/v1"
    listed = check(
        client.get(f"{root}/tests?module=reading&exam_type={exam_type}", headers=headers)
    )
    assert str(test.id) in {item["id"] for item in listed}
    detail = check(client.get(f"{root}/tests/{test.id}", headers=headers))
    assert [s["n_questions"] for s in detail["sections"]] == [13, 13, 14]

    started = check(
        client.post(
            f"{root}/attempts", json={"test_id": str(test.id), "mode": mode}, headers=headers
        )
    )
    path = f"{root}/attempts/{started['id']}"
    state = check(client.get(path, headers=headers))
    for body in (started, state):  # the scan covers all passages and questions, not an empty state
        assert all(s["passage"]["texts"] for s in body["sections"])
        served = [q["id"] for s in body["sections"] for g in s["groups"] for q in g["questions"]]
        assert served == [str(q) for ids in test.questions.values() for q in ids]
        assert len(served) == 40

    for n in (1, 2, 3):
        section = check(client.post(f"{path}/sections/{n}/start", headers=headers))
        assert section["passage"]["texts"]
        for route in ("audio", "transcript"):
            check(client.get(f"{path}/sections/{n}/{route}", headers=headers), 404, "not_found")
    for route in ("result", "feedback"):
        check(client.get(f"{path}/{route}", headers=headers), 409, "attempt_not_submitted")

    for question_id, response in test.wrong_responses.items():
        saved = check(
            client.put(
                f"{path}/answers/{question_id}", json={"response": response}, headers=headers
            )
        )
        assert saved["response"] == response
    payload = reading_answers(test)
    assert len(check(client.put(f"{path}/answers", json=payload, headers=headers))) == 40
    choice = str(next(iter(test.choice_questions)))
    invalid = {"response": {"choice": "no such option"}}
    check(
        client.put(f"{path}/answers/{choice}", json=invalid, headers=headers),
        422,
        "invalid_answer_payload",
    )
    check(
        client.put(
            f"{path}/answers",
            json={"answers": [{"question_id": choice, **invalid}]},
            headers=headers,
        ),
        422,
        "invalid_answer_payload",
    )
    assert len(check(client.get(path, headers=headers))["answers"]) == 40

    # After submit the same private data is there, so the scan above cannot pass vacuously.
    assert client.post(f"{path}/submit", headers=headers).status_code == 200
    result = client.get(f"{path}/result", headers=headers)
    assert result.status_code == 200, result.text
    rows = result.json()["questions"]
    assert {UUID(r["question_id"]): r["correct_answer"] for r in rows} == test.answer_key
    assert {r["evidence"]["quote"] for r in rows} == test.evidence_quotes
    for row in rows:
        assert set(row["evidence"]) == {"paragraph", "start_char", "end_char", "quote", "role"}
    with pytest.raises(AssertionError, match="private keys"):
        assert_no_private_data(result.json(), set())


@pytest.mark.parametrize("key", sorted(PRIVATE_KEYS))
def test_private_key_scan_finds_a_key_at_any_depth(key: str) -> None:
    with pytest.raises(AssertionError, match=key):
        assert_no_private_data({"sections": [{"groups": [{"questions": [{key: None}]}]}]}, set())


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("exam_type", EXAM_TYPES)
def test_reading_answers_lock_after_grace_but_submit_stays_open(
    client: TestClient,
    db: Cursor,
    make_user: Callable[[], UUID],
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
    exam_type: str,
    mode: str,
) -> None:
    monkeypatch.setenv("READING_EXAM_SECONDS", "3600")
    monkeypatch.setenv("READING_GRACE_SECONDS", "10")
    test = seed_reading_test(db, exam_type)
    user = make_user()
    headers = as_user(user)
    stub_services(client)
    path = f"/api/v1/attempts/{start_attempt(client, test, user, mode)['id']}"
    question_id, response = next(iter(test.wrong_responses.items()))

    def save() -> list[HttpResponse]:
        return [
            client.put(
                f"{path}/answers/{question_id}", json={"response": response}, headers=headers
            ),
            client.put(f"{path}/answers", json=reading_answers(test), headers=headers),
        ]

    clock.advance(3609)  # one second before the end of the grace period
    assert [r.status_code for r in save()] == [200, 200]
    clock.advance(1)
    for late in save():
        if mode == "practice":  # no deadline
            assert late.status_code == 200
            continue
        assert late.status_code == 409
        assert late.json()["error"]["code"] == "answer_not_editable"
        assert_no_private_data(late.json(), test.private_values | test.evidence_quotes)
    clock.advance(3600)
    assert client.post(f"{path}/submit", headers=headers).status_code == 200


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("exam_type", EXAM_TYPES)
def test_reading_attempt_is_owner_only(
    client: TestClient, db: Cursor, make_user: Callable[[], UUID], exam_type: str, mode: str
) -> None:
    test = seed_reading_test(db, exam_type)
    owner, stranger = make_user(), as_user(make_user())
    stub_services(client)
    path = f"/api/v1/attempts/{start_attempt(client, test, owner, mode)['id']}"
    question_id, response = next(iter(test.wrong_responses.items()))

    def refuse_all() -> None:
        replies = [
            client.get(path, headers=stranger),
            client.post(f"{path}/sections/1/start", headers=stranger),
            client.get(f"{path}/sections/1/audio", headers=stranger),
            client.get(f"{path}/sections/1/transcript", headers=stranger),
            client.put(
                f"{path}/answers/{question_id}", json={"response": response}, headers=stranger
            ),
            client.put(f"{path}/answers", json=reading_answers(test), headers=stranger),
            client.post(f"{path}/submit", headers=stranger),
            client.get(f"{path}/result", headers=stranger),
            client.get(f"{path}/feedback", headers=stranger),
        ]
        for reply in replies:
            assert reply.status_code == 403, f"{reply.status_code} {reply.text}"
            assert reply.json()["error"]["code"] == "forbidden"

    refuse_all()
    state = client.get(path, headers=as_user(owner)).json()
    assert state["status"] == "in_progress" and state["answers"] == []
    assert client.post(f"{path}/submit", headers=as_user(owner)).status_code == 200
    refuse_all()  # the answers in a submitted result are still the owner's only


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("exam_type", EXAM_TYPES)
def test_reading_submit_is_rate_limited_per_user(
    client: TestClient, db: Cursor, make_user: Callable[[], UUID], exam_type: str, mode: str
) -> None:
    test = seed_reading_test(db, exam_type)
    stub_services(client)
    first, second = make_user(), make_user()
    path = f"/api/v1/attempts/{start_attempt(client, test, first, mode)['id']}/submit"
    other = f"/api/v1/attempts/{start_attempt(client, test, second, mode)['id']}/submit"
    for _ in range(10):
        assert client.post(path, headers=as_user(first)).status_code == 200
    limited = client.post(path, headers=as_user(first))
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "rate_limited"
    assert client.post(other, headers=as_user(second)).status_code == 200


def test_answer_saves_get_the_same_rate_limit_treatment_as_listening(
    client: TestClient,
    db: Cursor,
    make_user: Callable[[], UUID],
    make_test: Callable[..., SeededTest],
) -> None:
    """Parity only: the platform has no answer-save limit today, for either module.

    If one is added for Listening alone, or for Reading alone, this test fails.
    """

    def statuses(test: SeededTest, question_id: UUID) -> list[int]:
        user = make_user()
        path = f"/api/v1/attempts/{start_attempt(client, test, user, 'practice')['id']}/answers"
        response = {"text": "fixture response"}
        batch = {"answers": [{"question_id": str(question_id), "response": response}]}
        codes = []
        for _ in range(30):
            single = client.put(
                f"{path}/{question_id}", json={"response": response}, headers=as_user(user)
            )
            many = client.put(path, json=batch, headers=as_user(user))
            codes += [single.status_code, many.status_code]
        return codes

    listening = make_test()
    expected = statuses(listening, listening.questions[1][0])
    assert expected[0] == 200
    for exam_type in EXAM_TYPES:
        reading = seed_reading_test(db, exam_type)
        text_question = next(q for q in reading.answer_key if q not in reading.choice_questions)
        assert statuses(reading, text_question) == expected
