from collections.abc import Callable
from typing import Any, cast
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.deps import Cursor
from app.routers.results import feedback_queue, grader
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


def test_submit_grades_with_the_real_grader(
    client: TestClient,
    db: Cursor,
    make_user: Callable[[], UUID],
    make_test: Callable[..., SeededTest],
) -> None:
    # No grader override: submit runs listening_core.grading.grade_attempt (L-26).
    seeded = make_test(sections=1)
    headers = as_user(make_user())
    api = cast(FastAPI, client.app)
    api.dependency_overrides[feedback_queue] = lambda: Mock()
    first, second, choice = seeded.questions[1]
    db.execute("SELECT correct_answer FROM questions WHERE id=%s", (first,))
    row = db.fetchone()
    assert row is not None
    key = row["correct_answer"]

    attempt = client.post(
        "/api/v1/attempts", headers=headers, json={"test_id": str(seeded.id), "mode": "practice"}
    ).json()["id"]
    path = f"/api/v1/attempts/{attempt}"
    client.post(path + "/sections/1/start", headers=headers).raise_for_status()
    for question, response in (
        (first, {"text": f"  {key.upper()} "}),
        (second, {"text": "Elsewhere"}),
        (choice, {"choice": "B"}),
    ):
        client.put(
            f"{path}/answers/{question}", headers=headers, json={"response": response}
        ).raise_for_status()

    submitted = client.post(path + "/submit", headers=headers)
    assert submitted.status_code == 200
    assert submitted.json()["raw_score"] == 2
    assert submitted.json()["section_scores"] == [{"section_no": 1, "raw_score": 2}]

    result = client.get(path + "/result", headers=headers)
    assert result.status_code == 200
    grades = {
        q["question_id"]: (q["is_correct"], q["reason_code"]) for q in result.json()["questions"]
    }
    assert grades == {
        str(first): (True, "correct"),
        str(second): (False, "wrong"),
        str(choice): (True, "correct"),
    }
    assert result.json()["raw_score"] == 2
