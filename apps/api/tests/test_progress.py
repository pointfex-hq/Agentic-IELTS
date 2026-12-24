import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any, cast
from unittest.mock import Mock
from uuid import UUID, uuid4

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


def _seed_reading_test_for_progress(db: Cursor) -> SeededTest:
    db.execute(
        """INSERT INTO tests (title, status, module, exam_type, blueprint)
        VALUES (%s, 'published', 'reading', 'academic', '{}') RETURNING id""",
        (f"Reading Progress {uuid4().hex[:6]}",),
    )
    row = db.fetchone()
    assert row is not None
    seeded = SeededTest(UUID(str(row["id"])))
    number = 0
    for section_no in (1, 2, 3):
        texts = [{"heading": None, "paragraphs": [{"label": "A", "text": "Reading passage text."}]}]
        db.execute(
            """INSERT INTO passages (exam_type, section_no, title, topic, texts, word_count,
            difficulty, status)
            VALUES ('academic', %s, %s, 'history', %s, 750, 3, 'approved') RETURNING id""",
            (section_no, f"Passage {section_no}", json.dumps(texts)),
        )
        passage = db.fetchone()
        assert passage is not None
        db.execute(
            """INSERT INTO sections (test_id, section_no, passage_id, instructions)
            VALUES (%s, %s, %s, %s) RETURNING id""",
            (seeded.id, section_no, passage["id"], f"Passage {section_no}"),
        )
        section = db.fetchone()
        assert section is not None
        db.execute(
            """INSERT INTO question_groups (section_id, position, type, instructions,
            word_limit, options, allow_reuse)
            VALUES (%s, 1, 'sentence_completion', 'Complete.', %s, NULL, false) RETURNING id""",
            (section["id"], json.dumps({"max_words": 2, "allow_number": True})),
        )
        group = db.fetchone()
        assert group is not None
        ids: list[UUID] = []
        for _ in range(4):
            number += 1
            db.execute(
                """INSERT INTO questions (test_id, group_id, number, prompt, correct_answer,
                accepted_answers, evidence, difficulty, status, prompt_versions)
                VALUES (%s, %s, %s, %s, '"word"', '["word"]', %s, 3, 'approved', '{}')
                RETURNING id""",
                (
                    seeded.id,
                    group["id"],
                    number,
                    json.dumps({"label": f"Q{number}"}),
                    json.dumps(
                        {
                            "paragraph": "A",
                            "start_char": 0,
                            "end_char": 7,
                            "quote": "Reading",
                            "role": "supports",
                        }
                    ),
                ),
            )
            q = db.fetchone()
            assert q is not None
            ids.append(UUID(str(q["id"])))
        seeded.questions[section_no] = ids
    return seeded


def test_progress_separates_listening_and_reading_by_module(
    db: Cursor,
    client: TestClient,
    make_user: Callable[[], UUID],
    make_test: Callable[..., SeededTest],
) -> None:
    user = make_user()
    headers = as_user(user)
    listening = make_test(sections=1)
    reading = _seed_reading_test_for_progress(db)

    # Record one submitted Listening attempt (3 wrong, spelling).
    db.execute(
        """INSERT INTO attempts(user_id,test_id,mode,section_nos,status,started_at,
        submitted_at,raw_score) VALUES (%s,%s,'practice','{1}','submitted',now(),now(),0)
        RETURNING id""",
        (user, listening.id),
    )
    l_row = db.fetchone()
    assert l_row is not None
    l_attempt = UUID(str(l_row["id"]))
    for q in listening.questions[1]:
        db.execute(
            """INSERT INTO answers(attempt_id,question_id,response,saved_at,is_correct,error_tags)
            VALUES (%s,%s,'{}',now(),false,ARRAY['spelling'])""",
            (l_attempt, q),
        )
    assert update_progress(db, l_attempt)
    assert not update_progress(db, l_attempt)

    # Record one submitted Reading attempt (12 sentence_completion: 2 correct, 10 wrong).
    db.execute(
        """INSERT INTO attempts(user_id,test_id,mode,section_nos,status,started_at,
        submitted_at,raw_score) VALUES (%s,%s,'exam','{1,2,3}','submitted',now(),now(),2)
        RETURNING id""",
        (user, reading.id),
    )
    r_row = db.fetchone()
    assert r_row is not None
    r_attempt = UUID(str(r_row["id"]))
    all_reading_qs = [q for ids in reading.questions.values() for q in ids]
    for idx, q in enumerate(all_reading_qs):
        ok = idx < 2
        db.execute(
            """INSERT INTO answers(attempt_id,question_id,response,saved_at,is_correct,error_tags)
            VALUES (%s,%s,'{}',now(),%s,%s)""",
            (r_attempt, q, ok, [] if ok else ["distractor_trap"]),
        )
    assert update_progress(db, r_attempt)
    assert not update_progress(db, r_attempt)

    l_prog = client.get("/api/v1/me/progress", headers=headers).json()
    l_explicit = client.get("/api/v1/me/progress?module=listening", headers=headers).json()
    assert l_prog == l_explicit
    assert [row["id"] for row in l_prog["history"]] == [str(l_attempt)]
    assert l_prog["error_tags"] == {"spelling": 3}
    assert {t["question_type"] for t in l_prog["type_accuracy"]} == {
        "form_completion",
        "mcq_single",
    }

    r_prog = client.get("/api/v1/me/progress?module=reading", headers=headers).json()
    assert [row["id"] for row in r_prog["history"]] == [str(r_attempt)]
    assert r_prog["error_tags"] == {"distractor_trap": 10}
    assert r_prog["type_accuracy"] == [
        {"question_type": "sentence_completion", "attempted": 12, "correct": 2}
    ]
    assert r_prog["weakest_types"] == ["sentence_completion"]

    bad = client.get("/api/v1/me/progress?module=writing", headers=headers)
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "invalid_request"
