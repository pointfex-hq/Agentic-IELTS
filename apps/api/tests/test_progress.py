from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any, cast
from unittest.mock import Mock
from uuid import UUID

import psycopg
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.deps import Cursor
from app.routers.results import feedback_queue
from app.services.feedback.tagging import TagClassification, tag_answers
from app.services.progress import update_progress
from listening_core.llm.fake import FakeLLMClient

from .conftest import SeededTest, as_user


def test_progress_after_tagging(
    db: Cursor,
    client: TestClient,
    make_user: Callable[[], UUID],
    make_test: Callable[..., SeededTest],
) -> None:
    user = make_user()
    seeded = make_test()
    path = "/api/v1/me/progress"

    def summary() -> dict[str, Any]:
        response = client.get(path, headers=as_user(user))
        assert response.status_code == 200
        return dict(response.json())

    assert client.get(path).status_code == 401
    assert summary()["history"] == []
    for i in range(2):
        db.execute(
            """INSERT INTO attempts(user_id,test_id,mode,section_nos,status,started_at,
          submitted_at,raw_score) VALUES (%s,%s,'practice','{1,2,3,4}','submitted',now(),now(),0)
          RETURNING id""",
            (user, seeded.id),
        )
        row = db.fetchone()
        assert row
        attempt = row["id"]
        for q in [q for ids in seeded.questions.values() for q in ids]:
            db.execute(
                """INSERT INTO answers(attempt_id,question_id,response,saved_at,is_correct)
                VALUES (%s,%s,'{}',now(),false)""",
                (attempt, q),
            )
        assert not update_progress(db, attempt)
        db.execute(
            "UPDATE answers SET error_tags=ARRAY['spelling'] WHERE attempt_id=%s", (attempt,)
        )
        assert update_progress(db, attempt)
        assert not update_progress(db, attempt)
        result = summary()
        assert result["weakest_types"] == (["form_completion"] if i else [])
        assert result["recent_type_accuracy"] == result["type_accuracy"]
        assert result["error_tags"] == {"spelling": 12 * (i + 1)}
        assert len(result["history"]) == i + 1


def test_submit_then_tagging_fills_progress(
    conn: psycopg.Connection[dict[str, Any]],
    client: TestClient,
    make_user: Callable[[], UUID],
    make_test: Callable[..., SeededTest],
) -> None:
    """The real path: submit (L-28 + L-26 grader), tagging (L-30), then GET /me/progress."""
    user = make_user()
    headers = as_user(user)
    seeded = make_test(sections=1)  # two form_completion questions and one mcq_single
    cast(FastAPI, client.app).dependency_overrides[feedback_queue] = lambda: Mock()
    text_question, _, choice_question = seeded.questions[1]

    attempt = client.post(
        "/api/v1/attempts", headers=headers, json={"test_id": str(seeded.id), "mode": "practice"}
    ).json()["id"]
    path = f"/api/v1/attempts/{attempt}"
    client.post(path + "/sections/1/start", headers=headers).raise_for_status()
    for question, response in (
        (text_question, {"text": "Elsewhere"}),
        (choice_question, {"choice": "A"}),
    ):
        client.put(
            f"{path}/answers/{question}", headers=headers, json={"response": response}
        ).raise_for_status()
    client.post(path + "/submit", headers=headers).raise_for_status()

    progress = client.get("/api/v1/me/progress", headers=headers).json()
    assert progress["type_accuracy"] == [] and progress["error_tags"] == {}

    @contextmanager
    def transaction() -> Iterator[Cursor]:
        with conn.transaction(), conn.cursor() as cursor:
            yield cursor

    fake = FakeLLMClient(
        {"TagClassification": TagClassification(error_tag="distractor_trap", confidence=0.9)}
    )
    tag_answers(UUID(attempt), llm=fake, model="tagger-model", transaction=transaction)

    progress = client.get("/api/v1/me/progress", headers=headers).json()
    assert progress["type_accuracy"] == [
        {"question_type": "form_completion", "attempted": 2, "correct": 0},
        {"question_type": "mcq_single", "attempted": 1, "correct": 0},
    ]
    # Two wrong answers go to the (fake) LLM, the unanswered one is tagged blank by rule.
    assert progress["error_tags"] == {"distractor_trap": 2, "blank": 1}
    assert [row["id"] for row in progress["history"]] == [attempt]

    # Tagging the same attempt again must not count it twice.
    tag_answers(UUID(attempt), llm=fake, model="tagger-model", transaction=transaction)
    assert client.get("/api/v1/me/progress", headers=headers).json() == progress
    assert len(fake.calls) == 2
