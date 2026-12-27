"""Submit and result API tests for Reading attempts (R-11, §R2, §R6, §R7)."""

import json
from collections.abc import Callable
from typing import cast
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.deps import Cursor
from app.routers.results import feedback_queue
from app.services.feedback.worker import default_lang

from .conftest import Clock, as_user

MakeUser = Callable[[], UUID]

_SECTION_COUNTS = ((1, 13), (2, 13), (3, 14))
_PARA_TEXT = "The observatory kept detailed tidal records along the southern coast."
_QUOTE = "detailed tidal records"


def _seed_reading_40(db: Cursor, *, exam_type: str) -> tuple[UUID, list[tuple[UUID, str]]]:
    """Seed a published 40-question Reading test (13/13/14 split).

    Returns ``(test_id, [(question_id, kind), ...])`` in question number order.
    """
    db.execute(
        """INSERT INTO tests (title, status, module, exam_type, blueprint)
        VALUES (%s, 'published', 'reading', %s, '{}') RETURNING id""",
        (f"Reading 40 {exam_type} {uuid4().hex[:6]}", exam_type),
    )
    test_row = db.fetchone()
    assert test_row is not None
    test_id = UUID(str(test_row["id"]))

    questions: list[tuple[UUID, str]] = []
    number = 0
    start_char = _PARA_TEXT.index(_QUOTE)
    evidence = {
        "paragraph": "A",
        "start_char": start_char,
        "end_char": start_char + len(_QUOTE),
        "quote": _QUOTE,
        "role": "supports",
    }
    for section_no, count in _SECTION_COUNTS:
        texts = [
            {
                "heading": None if exam_type == "academic" else f"Text {section_no}",
                "paragraphs": [{"label": "A", "text": _PARA_TEXT}],
            }
        ]
        db.execute(
            """INSERT INTO passages (exam_type, section_no, title, topic, texts, word_count,
            difficulty, status)
            VALUES (%s, %s, %s, 'history', %s, 800, 3, 'approved') RETURNING id""",
            (exam_type, section_no, f"Passage {section_no}", json.dumps(texts)),
        )
        passage = db.fetchone()
        assert passage is not None
        db.execute(
            """INSERT INTO sections (test_id, section_no, passage_id, instructions)
            VALUES (%s, %s, %s, %s) RETURNING id""",
            (test_id, section_no, passage["id"], f"Passage {section_no}"),
        )
        section = db.fetchone()
        assert section is not None
        # Split each section into sentence_completion (text) and mcq_single (choice).
        text_count = count - 3
        groups = [
            ("sentence_completion", {"max_words": 2, "allow_number": True}, None, text_count),
            ("mcq_single", None, [{"key": k, "text": f"Option {k}"} for k in "ABC"], 3),
        ]
        for position, (kind, word_limit, options, g_count) in enumerate(groups, start=1):
            db.execute(
                """INSERT INTO question_groups (section_id, position, type, instructions,
                word_limit, options, allow_reuse)
                VALUES (%s, %s, %s, 'Answer the questions.', %s, %s, false) RETURNING id""",
                (
                    section["id"],
                    position,
                    kind,
                    None if word_limit is None else json.dumps(word_limit),
                    None if options is None else json.dumps(options),
                ),
            )
            group = db.fetchone()
            assert group is not None
            for _ in range(g_count):
                number += 1
                answer = "B" if options else "tidal"
                accepted = [] if options else ["tidal"]
                db.execute(
                    """INSERT INTO questions (test_id, group_id, number, prompt, correct_answer,
                    accepted_answers, evidence, distractor_note, difficulty, status,
                    prompt_versions)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, 'distractor', 3, 'approved', '{}')
                    RETURNING id""",
                    (
                        test_id,
                        group["id"],
                        number,
                        json.dumps({"label": f"Question {number}"}),
                        json.dumps(answer),
                        json.dumps(accepted),
                        json.dumps(evidence),
                    ),
                )
                q = db.fetchone()
                assert q is not None
                questions.append((UUID(str(q["id"])), kind))
    assert len(questions) == 40
    return test_id, questions


@pytest.mark.parametrize(
    ("exam_type", "expected_band"),
    [("academic", 6.5), ("general", 5.5)],
)
def test_reading_submit_and_result_band_and_text_evidence(
    client: TestClient,
    db: Cursor,
    make_user: MakeUser,
    clock: Clock,
    exam_type: str,
    expected_band: float,
) -> None:
    test_id, questions = _seed_reading_40(db, exam_type=exam_type)
    owner = make_user()
    other = make_user()
    headers = as_user(owner)

    queue = Mock()
    cast(FastAPI, client.app).dependency_overrides[feedback_queue] = lambda: queue

    attempt_id = client.post(
        "/api/v1/attempts",
        json={"test_id": str(test_id), "mode": "exam"},
        headers=headers,
    ).json()["id"]
    path = f"/api/v1/attempts/{attempt_id}"

    # Result before submit returns 409 attempt_not_submitted.
    early = client.get(f"{path}/result", headers=headers)
    assert early.status_code == 409
    assert early.json()["error"]["code"] == "attempt_not_submitted"

    # Answer 27 questions correctly and 13 incorrectly.
    payload = []
    for idx, (qid, kind) in enumerate(questions):
        if idx < 27:
            resp = {"choice": "B"} if kind == "mcq_single" else {"text": "tidal"}
        else:
            resp = {"choice": "A"} if kind == "mcq_single" else {"text": "wrong"}
        payload.append({"question_id": str(qid), "response": resp})
    saved = client.put(f"{path}/answers", json={"answers": payload}, headers=headers)
    assert saved.status_code == 200

    # Submit is allowed even after the exam deadline + grace has passed.
    clock.advance(4000)
    submitted = client.post(f"{path}/submit", headers=headers)
    assert submitted.status_code == 200
    body = submitted.json()
    assert body["module"] == "reading"
    assert body["exam_type"] == exam_type
    assert body["raw_score"] == 27
    assert body["band_estimate"] == expected_band
    assert body["label"] == "Estimated"
    assert body["accuracy_percent"] == pytest.approx(67.5)
    assert body["section_scores"] == [
        {"section_no": 1, "raw_score": 13},
        {"section_no": 2, "raw_score": 13},
        {"section_no": 3, "raw_score": 1},
    ]

    # Double submit matches Listening behaviour (idempotent, enqueues feedback once).
    again = client.post(f"{path}/submit", headers=headers)
    assert again.status_code == 200
    assert again.json() == body
    queue.enqueue.assert_called_once_with(UUID(attempt_id), default_lang())

    # GET /result returns full details with TextEvidence on every row.
    result_resp = client.get(f"{path}/result", headers=headers)
    assert result_resp.status_code == 200
    result = result_resp.json()
    assert result["module"] == "reading"
    assert result["exam_type"] == exam_type
    assert result["raw_score"] == 27
    assert result["band_estimate"] == expected_band
    assert len(result["questions"]) == 40
    for q in result["questions"]:
        ev = q["evidence"]
        assert set(ev) == {"paragraph", "start_char", "end_char", "quote", "role"}
        assert ev["paragraph"] == "A"
        assert ev["quote"] == _QUOTE
        assert ev["role"] == "supports"
        assert ev["end_char"] > ev["start_char"]

    # Another user cannot read the result or submit the attempt.
    assert client.get(f"{path}/result", headers=as_user(other)).status_code == 403
    assert client.post(f"{path}/submit", headers=as_user(other)).status_code == 403


def test_reading_partial_practice_has_no_band_estimate(
    client: TestClient, db: Cursor, make_user: MakeUser
) -> None:
    test_id, questions = _seed_reading_40(db, exam_type="academic")
    headers = as_user(make_user())
    cast(FastAPI, client.app).dependency_overrides[feedback_queue] = lambda: Mock()

    attempt_id = client.post(
        "/api/v1/attempts",
        json={"test_id": str(test_id), "mode": "practice", "section_nos": [1]},
        headers=headers,
    ).json()["id"]
    path = f"/api/v1/attempts/{attempt_id}"
    # Answer first 5 questions of section 1 correctly.
    for qid, kind in questions[:5]:
        resp = {"choice": "B"} if kind == "mcq_single" else {"text": "tidal"}
        client.put(
            f"{path}/answers/{qid}", json={"response": resp}, headers=headers
        ).raise_for_status()

    submitted = client.post(f"{path}/submit", headers=headers)
    assert submitted.status_code == 200
    body = submitted.json()
    assert body["raw_score"] == 5
    assert body["band_estimate"] is None
    assert body["label"] == "Partial attempt: raw score only"
    assert body["section_scores"] == [{"section_no": 1, "raw_score": 5}]
