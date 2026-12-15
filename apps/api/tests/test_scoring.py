from collections.abc import Callable
from types import ModuleType
from typing import Any, cast
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.deps import Cursor
from app.routers.results import feedback_queue, grader
from app.services import scoring
from app.services.feedback.worker import default_lang
from app.services.scoring import GradedSlot, ScoredSlot, band_for, summarize
from listening_core.schemas.question_bank import QuestionType

from .conftest import SeededTest, as_user


def test_every_band_boundary() -> None:
    expected = (
        [None] * 11
        + [4] * 2
        + [4.5] * 3
        + [5] * 2
        + [5.5] * 5
        + [6] * 3
        + [6.5] * 4
        + [7] * 2
        + [7.5] * 3
        + [8] * 2
        + [8.5] * 2
        + [9] * 2
    )
    assert [band_for(i, 40)["band"] for i in range(41)] == expected


def test_section_totals_and_partial() -> None:
    kind = QuestionType.MATCHING
    slot = ScoredSlot(uuid4(), 1, kind, True)
    result = summarize([slot, ScoredSlot(uuid4(), 2, kind, False)])
    assert result["band_estimate"] is None
    assert result["section_scores"] == {1: 1, 2: 0}
    assert result["type_counts"] == {kind: (2, 1)}
    with pytest.raises(ValueError, match="duplicate"):
        summarize([slot, slot])


def test_submit_and_read_stored_result(
    client: TestClient,
    db: Cursor,
    make_user: Callable[[], UUID],
    make_test: Callable[..., SeededTest],
) -> None:
    seeded = make_test(sections=1)
    headers = as_user(make_user())
    api = cast(FastAPI, client.app)
    calls = []

    def grade(rows: list[dict[str, Any]]) -> list[GradedSlot]:
        calls.append(len(rows))
        return [
            GradedSlot(
                question_id=r["question_id"],
                is_correct=r["response"] is not None,
                reason_code="correct" if r["response"] else "blank",
            )
            for r in rows
        ]

    queue = Mock()
    api.dependency_overrides[grader] = lambda: grade
    api.dependency_overrides[feedback_queue] = lambda: queue
    attempt = client.post(
        "/api/v1/attempts", headers=headers, json={"test_id": str(seeded.id), "mode": "practice"}
    ).json()["id"]
    path = f"/api/v1/attempts/{attempt}"
    before = client.get(path + "/result", headers=headers)
    assert before.status_code == 409 and before.json()["error"]["code"] == "attempt_not_submitted"
    client.post(path + "/sections/1/start", headers=headers).raise_for_status()
    client.put(
        path + "/answers/" + str(seeded.questions[1][0]),
        headers=headers,
        json={"response": {"text": "fixture"}},
    ).raise_for_status()
    first = client.post(path + "/submit", headers=headers)
    first.raise_for_status()
    assert client.post(path + "/submit", headers=headers).json() == first.json()
    queue.enqueue.assert_called_once_with(UUID(attempt), default_lang())
    assert calls == [3]
    result = client.get(path + "/result", headers=headers).json()
    assert result["raw_score"] == sum(q["is_correct"] for q in result["questions"]) == 1
    assert result["band_estimate"] is None and result["accuracy_percent"] == pytest.approx(100 / 3)
    assert sum(t["attempted"] for t in result["type_accuracy"]) == 3
    assert len(result["questions"]) == 3 and all(q["evidence"] for q in result["questions"])
    db.execute("SELECT raw_score FROM attempts WHERE id=%s", (attempt,))
    assert db.fetchone() == {"raw_score": result["raw_score"]}
    assert client.get(path + "/result", headers=as_user(make_user())).status_code == 403


def test_submit_returns_not_implemented_without_grade_attempt(
    client: TestClient,
    make_user: Callable[[], UUID],
    make_test: Callable[..., SeededTest],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # L-25 provides the grading package while L-26 still owns its grade_attempt export.
    monkeypatch.setattr(scoring, "import_module", ModuleType)
    seeded = make_test(sections=1)
    headers = as_user(make_user())
    attempt = client.post(
        "/api/v1/attempts", headers=headers, json={"test_id": str(seeded.id), "mode": "practice"}
    )
    attempt.raise_for_status()

    response = client.post(f"/api/v1/attempts/{attempt.json()['id']}/submit", headers=headers)
    assert response.status_code == 501
    assert response.json()["error"]["code"] == "not_implemented"
