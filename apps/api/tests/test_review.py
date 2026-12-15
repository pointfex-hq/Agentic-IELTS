"""Post-submit review: section transcript and audio replay (MASTER_CONTEXT §4, §7)."""

import json
from collections.abc import Callable
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.deps import Cursor
from app.routers.audio import audio_signer
from app.schemas.http import SignedAudio

from .conftest import Clock, SeededTest, as_user

MakeTest = Callable[..., SeededTest]
MakeUser = Callable[[], UUID]

SEGMENTS: list[dict[str, Any]] = [
    {"start_s": 0.0, "end_s": 4.5, "speaker": "Receptionist", "text": "Good morning.", "words": []},
    {
        "start_s": 4.5,
        "end_s": 9.0,
        "speaker": "Caller",
        "text": "I'd like to book a room.",
        "words": [{"w": "I'd", "start_s": 4.5, "end_s": 4.7}],
    },
]


@pytest.fixture
def signed(client: TestClient, clock: Clock) -> list[str]:
    issued: list[str] = []

    def sign(key: str) -> SignedAudio:
        issued.append(key)
        return SignedAudio(url=f"https://audio.test/{key}", expires_at=clock.now)

    cast(FastAPI, client.app).dependency_overrides[audio_signer] = lambda: sign
    return issued


def add_transcript(db: Cursor, test: SeededTest, section_no: int, segments: object) -> None:
    db.execute(
        """INSERT INTO transcripts (audio_id, segments, source)
        SELECT audio_id, %s::jsonb, 'script_aligned' FROM sections
        WHERE test_id = %s AND section_no = %s""",
        (json.dumps(segments), test.id, section_no),
    )


def start(
    client: TestClient, test: SeededTest, user: UUID, mode: str, sections: list[int] | None = None
) -> str:
    body: dict[str, Any] = {"test_id": str(test.id), "mode": mode}
    if sections is not None:
        body["section_nos"] = sections
    response = client.post("/api/v1/attempts", json=body, headers=as_user(user))
    assert response.status_code == 200
    return str(response.json()["id"])


def submit(db: Cursor, attempt: str) -> None:
    """Submitted state only: grading is not what these tests are about."""
    db.execute(
        "UPDATE attempts SET status = 'submitted', submitted_at = now() WHERE id = %s",
        (attempt,),
    )


def error(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


def test_transcript_only_after_submit_and_without_word_timings(
    client: TestClient, db: Cursor, make_test: MakeTest, make_user: MakeUser
) -> None:
    test, user = make_test(), make_user()
    add_transcript(db, test, 1, SEGMENTS)
    attempt = start(client, test, user, "practice")
    path = f"/api/v1/attempts/{attempt}/sections/1/transcript"

    assert error(client.get(path, headers=as_user(user))) == (409, "attempt_not_submitted")
    submit(db, attempt)

    response = client.get(path, headers=as_user(user))
    assert response.status_code == 200
    assert response.json() == {
        "section_no": 1,
        "segments": [
            {key: segment[key] for key in ("start_s", "end_s", "speaker", "text")}
            for segment in SEGMENTS
        ],
    }


def test_transcript_is_owner_only_and_for_the_attempts_own_sections(
    client: TestClient, db: Cursor, make_test: MakeTest, make_user: MakeUser
) -> None:
    test, owner = make_test(), make_user()
    for section_no in (1, 2):
        add_transcript(db, test, section_no, SEGMENTS)
    attempt = start(client, test, owner, "practice", sections=[1])
    submit(db, attempt)
    base = f"/api/v1/attempts/{attempt}/sections"

    assert error(client.get(f"{base}/1/transcript", headers=as_user(make_user()))) == (
        403,
        "forbidden",
    )
    assert error(client.get(f"{base}/2/transcript", headers=as_user(owner))) == (
        409,
        "section_not_started",
    )
    unknown = f"/api/v1/attempts/{uuid4()}/sections/1/transcript"
    assert error(client.get(unknown, headers=as_user(owner))) == (404, "attempt_not_found")
    assert client.get(f"{base}/5/transcript", headers=as_user(owner)).status_code == 422
    assert client.get(f"{base}/1/transcript").status_code == 401


@pytest.mark.parametrize("stored", [None, [{"start_s": 0.0}]], ids=["missing", "unreadable"])
def test_transcript_missing_or_unreadable_is_not_found(
    client: TestClient,
    db: Cursor,
    make_test: MakeTest,
    make_user: MakeUser,
    stored: object,
) -> None:
    test, user = make_test(), make_user()
    if stored is not None:
        add_transcript(db, test, 1, stored)
    attempt = start(client, test, user, "practice")
    submit(db, attempt)

    path = f"/api/v1/attempts/{attempt}/sections/1/transcript"
    assert error(client.get(path, headers=as_user(user))) == (404, "not_found")


def test_exam_audio_replays_after_submit_without_counting(
    client: TestClient, db: Cursor, make_test: MakeTest, make_user: MakeUser, signed: list[str]
) -> None:
    test, user = make_test(), make_user()
    attempt = start(client, test, user, "exam")
    base = f"/api/v1/attempts/{attempt}/sections"
    client.post(f"{base}/1/start", headers=as_user(user)).raise_for_status()
    assert client.get(f"{base}/1/audio", headers=as_user(user)).status_code == 200
    assert client.get(f"{base}/1/audio", headers=as_user(user)).status_code == 403  # once
    submit(db, attempt)

    for section_no in (1, 1, 4):  # replays, and a section the learner never reached
        assert client.get(f"{base}/{section_no}/audio", headers=as_user(user)).status_code == 200
    assert len(signed) == 4

    db.execute(
        "SELECT section_no, audio_play_count FROM attempt_sections WHERE attempt_id = %s",
        (attempt,),
    )
    assert db.fetchall() == [{"section_no": 1, "audio_play_count": 1}]  # review plays not counted
    assert error(client.post(f"{base}/2/start", headers=as_user(user))) == (
        409,
        "attempt_already_submitted",
    )


def test_review_audio_is_only_for_the_attempts_sections_and_owner(
    client: TestClient, db: Cursor, make_test: MakeTest, make_user: MakeUser, signed: list[str]
) -> None:
    test, owner = make_test(), make_user()
    attempt = start(client, test, owner, "practice", sections=[2])
    submit(db, attempt)
    base = f"/api/v1/attempts/{attempt}/sections"

    assert client.get(f"{base}/2/audio", headers=as_user(owner)).status_code == 200
    assert error(client.get(f"{base}/1/audio", headers=as_user(owner))) == (
        409,
        "section_not_started",
    )
    assert error(client.get(f"{base}/2/audio", headers=as_user(make_user()))) == (
        403,
        "forbidden",
    )
    assert len(signed) == 1
