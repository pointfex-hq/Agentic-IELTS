from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.errors import ApiError, UnimplementedRouteError
from app.routers.audio import audio_signer
from app.schemas.http import SignedAudio
from app.services.modes import (
    AttemptWindow,
    SectionWindow,
    can_issue_audio,
    check_start,
    is_editable,
    is_reading_editable,
    reading_exam_deadline,
    reading_exam_window,
    review_window,
    section_deadline,
)

from .conftest import Clock, SeededTest, as_user

MakeTest = Callable[..., SeededTest]
MakeUser = Callable[[], UUID]
START = datetime(2026, 1, 15, 9, 0, tzinfo=UTC)
REVIEW = timedelta(seconds=120)


def exam(*sections: SectionWindow, current: int | None = None) -> AttemptWindow:
    return AttemptWindow("exam", False, current, (1, 2, 3, 4), sections)


def code(call: Callable[[], object]) -> str:
    with pytest.raises(ApiError) as error:
        call()
    return error.value.code


# ------------------------------------------------------------------ pure rules


def test_deadline_and_review_window() -> None:
    assert section_deadline(START, 60) - START == timedelta(seconds=90)
    assert review_window({}) == REVIEW
    assert review_window({"EXAM_REVIEW_SECONDS": "30"}) == timedelta(seconds=30)
    with pytest.raises(ValueError):
        section_deadline(START, -1)
    with pytest.raises(ValueError):
        review_window({"EXAM_REVIEW_SECONDS": "-1"})


def test_exam_sections_start_in_order() -> None:
    one = SectionWindow(1, START, START + timedelta(minutes=5))
    assert code(lambda: check_start(exam(), 2)) == "section_not_started"
    check_start(exam(), 1)
    check_start(exam(one, current=1), 2)
    assert code(lambda: check_start(exam(one, current=1), 3)) == "section_not_started"
    practice = AttemptWindow("practice", False, None, (1, 2, 3, 4))
    check_start(practice, 4)


def test_exam_audio_once_and_only_for_the_current_section() -> None:
    deadline = START + timedelta(seconds=90)
    fresh = SectionWindow(1, START, deadline, 0)
    can_issue_audio(exam(fresh, current=1), 1, START)
    played = SectionWindow(1, START, deadline, 1)
    assert code(lambda: can_issue_audio(exam(played, current=1), 1, START)) == (
        "audio_already_played"
    )
    assert code(lambda: can_issue_audio(exam(fresh, current=1), 1, deadline)) == (
        "audio_already_played"
    )
    two = SectionWindow(2, START, deadline, 0)
    assert code(lambda: can_issue_audio(exam(fresh, two, current=2), 1, START)) == (
        "audio_already_played"
    )
    assert code(lambda: can_issue_audio(exam(fresh, current=1), 3, START)) == (
        "section_not_started"
    )


def test_practice_replays_freely() -> None:
    played = SectionWindow(2, START, None, 7)
    attempt = AttemptWindow("practice", False, 2, (1, 2, 3, 4), (played,))
    can_issue_audio(attempt, 2, START + timedelta(days=1))


def test_answers_lock_after_the_final_review_window() -> None:
    sections = tuple(
        SectionWindow(n, START, START + timedelta(minutes=n * 10)) for n in (1, 2, 3, 4)
    )
    attempt = exam(*sections, current=4)
    final = START + timedelta(minutes=40) + REVIEW
    assert is_editable(attempt, 1, final - timedelta(microseconds=1), REVIEW)
    assert not is_editable(attempt, 1, final, REVIEW)
    in_section_two = exam(*sections[:2], current=2)
    assert is_editable(in_section_two, 2, START, REVIEW)
    assert not is_editable(in_section_two, 3, START, REVIEW)
    submitted = AttemptWindow("practice", True, 1, (1,))
    assert not is_editable(submitted, 1, START, REVIEW)


# ------------------------------------------------------------------ through the API


@pytest.fixture
def signed(client: TestClient) -> list[str]:
    issued: list[str] = []

    def sign(key: str) -> SignedAudio:
        issued.append(key)
        return SignedAudio(url=f"https://audio.test/{key}", expires_at=START)

    client.app.dependency_overrides[audio_signer] = lambda: sign  # type: ignore[attr-defined]
    return issued


def start(client: TestClient, test: SeededTest, user: UUID, mode: str) -> dict[str, Any]:
    response = client.post(
        "/api/v1/attempts", json={"test_id": str(test.id), "mode": mode}, headers=as_user(user)
    )
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    return body


def test_exam_flow_on_the_server_clock(
    client: TestClient,
    make_test: MakeTest,
    make_user: MakeUser,
    clock: Clock,
    signed: list[str],
) -> None:
    test, user = make_test(audio_seconds=60), make_user()
    headers = as_user(user)
    base = f"/api/v1/attempts/{start(client, test, user, 'exam')['id']}/sections"

    early = client.get(f"{base}/1/audio", headers=headers)
    assert early.status_code == 409 and early.json()["error"]["code"] == "section_not_started"
    skip = client.post(f"{base}/2/start", headers=headers)
    assert skip.status_code == 409

    section = client.post(f"{base}/1/start", headers=headers).json()
    assert section["deadline_at"] == "2026-01-15T09:01:30Z"
    assert client.get(f"{base}/1/audio", headers=headers).status_code == 200
    replay = client.get(f"{base}/1/audio", headers=headers)
    assert replay.status_code == 403
    assert replay.json()["error"]["code"] == "audio_already_played"
    assert len(signed) == 1

    clock.advance(95)
    client.post(f"{base}/2/start", headers=headers)
    back = client.get(f"{base}/1/audio", headers=headers)
    assert back.status_code == 403
    clock.advance(91)  # past section 2's deadline without playing it
    late = client.get(f"{base}/2/audio", headers=headers)
    assert late.status_code == 403
    assert len(signed) == 1


def test_practice_allows_replay_and_any_order(
    client: TestClient, make_test: MakeTest, make_user: MakeUser, signed: list[str]
) -> None:
    test, user = make_test(), make_user()
    headers = as_user(user)
    base = f"/api/v1/attempts/{start(client, test, user, 'practice')['id']}/sections"
    section = client.post(f"{base}/3/start", headers=headers).json()
    assert section["deadline_at"] is None
    for _ in range(3):
        assert client.get(f"{base}/3/audio", headers=headers).status_code == 200
    assert len(signed) == 3


def test_unavailable_signer_does_not_consume_the_play(
    client: TestClient, make_test: MakeTest, make_user: MakeUser
) -> None:
    test, user = make_test(), make_user()
    headers = as_user(user)
    base = f"/api/v1/attempts/{start(client, test, user, 'exam')['id']}/sections"
    client.post(f"{base}/1/start", headers=headers)

    def unavailable(key: str) -> SignedAudio:
        raise UnimplementedRouteError

    client.app.dependency_overrides[audio_signer] = lambda: unavailable  # type: ignore[attr-defined]
    pending = client.get(f"{base}/1/audio", headers=headers)
    assert pending.status_code == 501

    def sign(key: str) -> SignedAudio:
        return SignedAudio(url="https://audio.test/x", expires_at=START)

    client.app.dependency_overrides[audio_signer] = lambda: sign  # type: ignore[attr-defined]
    assert client.get(f"{base}/1/audio", headers=headers).status_code == 200


def test_audio_is_owner_only(
    client: TestClient, make_test: MakeTest, make_user: MakeUser, signed: list[str]
) -> None:
    test, owner, other = make_test(), make_user(), make_user()
    base = f"/api/v1/attempts/{start(client, test, owner, 'exam')['id']}/sections"
    client.post(f"{base}/1/start", headers=as_user(owner))
    assert client.get(f"{base}/1/audio", headers=as_user(other)).status_code == 403
    assert signed == []


# ------------------------------------------------------------------ reading pure rules (R-10)


def test_reading_exam_window_and_deadline() -> None:
    duration, grace = reading_exam_window({})
    assert duration == timedelta(seconds=3600)
    assert grace == timedelta(seconds=10)
    assert reading_exam_deadline(START, duration) == START + timedelta(hours=1)
    custom_duration, custom_grace = reading_exam_window(
        {"READING_EXAM_SECONDS": "1800", "READING_GRACE_SECONDS": "15"}
    )
    assert custom_duration == timedelta(seconds=1800)
    assert custom_grace == timedelta(seconds=15)
    with pytest.raises(ValueError):
        reading_exam_deadline(START, timedelta(seconds=-1))


def test_reading_pure_clock_rules() -> None:
    deadline = START + timedelta(seconds=3600)
    grace = timedelta(seconds=10)
    sections = tuple(SectionWindow(n, START, deadline, 0) for n in (1, 2, 3))
    reading_exam = AttemptWindow("exam", False, 1, (1, 2, 3), sections, module="reading")

    # Section start is idempotent for any included section; audio is always 404.
    check_start(reading_exam, 3)
    assert code(lambda: check_start(reading_exam, 4)) == "section_not_started"
    assert code(lambda: can_issue_audio(reading_exam, 1, START)) == "not_found"

    # Free movement across sections 1..3 up to deadline + grace.
    assert is_reading_editable(reading_exam, 3, deadline + timedelta(seconds=5), grace)
    assert is_reading_editable(reading_exam, 1, deadline + timedelta(seconds=9), grace)
    assert not is_reading_editable(reading_exam, 1, deadline + timedelta(seconds=10), grace)
    assert not is_reading_editable(reading_exam, 1, deadline + timedelta(seconds=11), grace)
    assert is_editable(
        reading_exam, 2, deadline + timedelta(seconds=5), REVIEW, reading_grace=grace
    )
    assert not is_editable(
        reading_exam, 2, deadline + timedelta(seconds=11), REVIEW, reading_grace=grace
    )

    # Practice has no deadline; submitted is locked.
    practice = AttemptWindow(
        "practice", False, 2, (2,), (SectionWindow(2, START, None, 0),), module="reading"
    )
    assert is_reading_editable(practice, 2, START + timedelta(days=2), grace)
    assert not is_reading_editable(practice, 1, START, grace)
    submitted = AttemptWindow("exam", True, 1, (1, 2, 3), sections, module="reading")
    assert not is_reading_editable(submitted, 1, START, grace)
    assert code(lambda: check_start(submitted, 1)) == "attempt_already_submitted"
