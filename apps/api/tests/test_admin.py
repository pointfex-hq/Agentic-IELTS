"""Admin question-bank endpoints for the review tool (L-18).

Seeded rows follow the real schema (MASTER_CONTEXT §5) and every request goes through the
FastAPI app, so the API contract, auth and transaction handling are exercised.
"""

import json
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.deps import Cursor

ADMIN_KEY = "review-admin-key"
QUOTE = "near the park entrance"
TRANSCRIPT_TEXT = "The new station is near the park entrance and the market."
PASSED = {"passed": True, "reasons": [], "solver_answer": "park", "confidence": 0.92}


@pytest.fixture(autouse=True)
def admin_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADMIN_API_KEY", ADMIN_KEY)
    monkeypatch.setenv("AUDIO_URL_SECRET", "review-audio-secret")


def admin_headers() -> dict[str, str]:
    return {"X-Admin-Key": ADMIN_KEY}


@dataclass
class SeededTest:
    test_id: UUID
    questions: list[UUID] = field(default_factory=list)
    groups: dict[UUID, str] = field(default_factory=dict)  # question id -> group type


def seed_questions(
    db: Cursor,
    *,
    count: int = 40,
    status: str = "validated",
    validation: dict[str, Any] | None = None,
    with_transcript: bool = True,
    quote: str = QUOTE,
) -> SeededTest:
    """Create one draft test with ``count`` form-completion questions, 10 per section."""
    db.execute(
        "INSERT INTO tests (title, status, blueprint) VALUES (%s, 'draft', '{}') RETURNING id",
        (f"Review {uuid4().hex[:8]}",),
    )
    row = db.fetchone()
    assert row is not None
    seeded = SeededTest(test_id=UUID(str(row["id"])))

    sections: dict[int, dict[str, UUID]] = {}
    for number in range(1, count + 1):
        section_no = (number - 1) // 10 + 1
        if section_no not in sections:
            sections[section_no] = _seed_section(
                db, seeded.test_id, section_no, with_transcript=with_transcript
            )
        section = sections[section_no]
        db.execute(
            """INSERT INTO questions (test_id, group_id, number, prompt, correct_answer,
            accepted_answers, evidence, difficulty, status, validation, prompt_versions)
            VALUES (%s, %s, %s, %s, %s, %s, %s, 3, %s, %s, '{}') RETURNING id""",
            (
                seeded.test_id,
                section["group_id"],
                number,
                json.dumps({"label": f"Answer {number}"}),
                json.dumps("park"),
                json.dumps(["park", "the park"]),
                json.dumps({"start_s": 10.0, "end_s": 12.0, "quote": quote}),
                status,
                None if validation is None else json.dumps(validation),
            ),
        )
        question = db.fetchone()
        assert question is not None
        question_id = UUID(str(question["id"]))
        seeded.questions.append(question_id)
        seeded.groups[question_id] = "form_completion"
    return seeded


def seed_mcq(db: Cursor, *, status: str = "validated") -> tuple[UUID, UUID]:
    """One mcq_single question whose group has options A/B/C."""
    db.execute(
        "INSERT INTO tests (title, status, blueprint) VALUES (%s, 'draft', '{}') RETURNING id",
        (f"Review MCQ {uuid4().hex[:8]}",),
    )
    row = db.fetchone()
    assert row is not None
    test_id = UUID(str(row["id"]))
    section = _seed_section(db, test_id, 1, with_transcript=True, group_type="mcq_single")
    db.execute(
        """INSERT INTO questions (test_id, group_id, number, prompt, correct_answer,
        accepted_answers, evidence, difficulty, status, validation, prompt_versions)
        VALUES (%s, %s, 1, %s, %s, '[]', %s, 3, %s, NULL, '{}') RETURNING id""",
        (
            test_id,
            section["group_id"],
            json.dumps({"stem": "Which platform does the train leave from?"}),
            json.dumps("B"),
            json.dumps({"start_s": 10.0, "end_s": 12.0, "quote": QUOTE}),
            status,
        ),
    )
    question = db.fetchone()
    assert question is not None
    return test_id, UUID(str(question["id"]))


def seed_matching_group(
    db: Cursor,
    *,
    count: int = 4,
    status: str = "approved",
    validation: dict[str, Any] | None = PASSED,
) -> tuple[UUID, list[UUID]]:
    """One matching group with ``count`` approved questions and shared options."""
    db.execute(
        "INSERT INTO tests (title, status, blueprint) VALUES (%s, 'draft', '{}') RETURNING id",
        (f"Review matching {uuid4().hex[:8]}",),
    )
    row = db.fetchone()
    assert row is not None
    test_id = UUID(str(row["id"]))
    section = _seed_section(
        db, test_id, 1, with_transcript=True, group_type="matching", option_keys="ABCDE"
    )
    ids: list[UUID] = []
    for number in range(1, count + 1):
        db.execute(
            """INSERT INTO questions (test_id, group_id, number, prompt, correct_answer,
            accepted_answers, evidence, difficulty, status, validation, prompt_versions)
            VALUES (%s, %s, %s, %s, %s, '[]', %s, 3, %s, %s, '{}') RETURNING id""",
            (
                test_id,
                section["group_id"],
                number,
                json.dumps({"item": f"Item {number}"}),
                json.dumps("ABCDE"[number - 1]),
                json.dumps({"start_s": 10.0, "end_s": 12.0, "quote": QUOTE}),
                status,
                None if validation is None else json.dumps(validation),
            ),
        )
        question = db.fetchone()
        assert question is not None
        ids.append(UUID(str(question["id"])))
    return test_id, ids


def _seed_section(
    db: Cursor,
    test_id: UUID,
    section_no: int,
    *,
    with_transcript: bool,
    group_type: str = "form_completion",
    option_keys: str = "ABC",
) -> dict[str, UUID]:
    db.execute(
        """INSERT INTO audios (storage_key, duration_s, source, speakers, qa_status)
        VALUES (%s, 60.0, 'tts', '[]', 'pass') RETURNING id""",
        (f"audio/{uuid4()}.mp3",),
    )
    audio = db.fetchone()
    assert audio is not None
    if with_transcript:
        segments = [
            {
                "start_s": 0.0,
                "end_s": 30.0,
                "speaker": "1",
                "text": TRANSCRIPT_TEXT,
                "words": [],
            }
        ]
        db.execute(
            """INSERT INTO transcripts (audio_id, segments, source)
            VALUES (%s, %s, 'script_aligned')""",
            (audio["id"], json.dumps(segments)),
        )
    db.execute(
        """INSERT INTO sections (test_id, section_no, audio_id, instructions)
        VALUES (%s, %s, %s, %s) RETURNING id""",
        (test_id, section_no, audio["id"], f"Section {section_no}"),
    )
    section = db.fetchone()
    assert section is not None
    word_limit = (
        json.dumps({"max_words": 2, "allow_number": True})
        if group_type == "form_completion"
        else None
    )
    options = (
        None
        if group_type == "form_completion"
        else json.dumps([{"key": key, "text": f"Option {key}"} for key in option_keys])
    )
    db.execute(
        """INSERT INTO question_groups (section_id, position, type, instructions,
        word_limit, options, allow_reuse)
        VALUES (%s, 1, %s, 'Answer the questions.', %s, %s, false) RETURNING id""",
        (section["id"], group_type, word_limit, options),
    )
    group = db.fetchone()
    assert group is not None
    return {"audio_id": UUID(str(audio["id"])), "group_id": UUID(str(group["id"]))}


def _status(db: Cursor, question_id: UUID) -> str:
    db.execute(
        "SELECT status, reject_reason, validation FROM questions WHERE id = %s",
        (question_id,),
    )
    row = db.fetchone()
    assert row is not None
    return str(row["status"])


# ------------------------------------------------------------------ auth and queue


@pytest.mark.parametrize("headers", [{}, {"X-Admin-Key": "wrong"}])
def test_admin_routes_require_key(client: TestClient, db: Cursor, headers: dict[str, str]) -> None:
    seeded = seed_questions(db, count=1)
    response = client.get("/api/v1/admin/questions", headers=headers)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"
    detail = client.get(f"/api/v1/admin/questions/{seeded.questions[0]}", headers=headers)
    assert detail.status_code == 403


def test_list_questions_filters_by_status_and_test(client: TestClient, db: Cursor) -> None:
    seeded = seed_questions(db)
    other = seed_questions(db, count=1, status="approved")

    everything = client.get("/api/v1/admin/questions", headers=admin_headers())
    assert everything.status_code == 200
    payload = everything.json()
    assert len(payload) == 41
    assert {row["status"] for row in payload} == {"validated", "approved"}

    validated = client.get(
        "/api/v1/admin/questions?status=validated", headers=admin_headers()
    ).json()
    assert len(validated) == 40
    assert {row["test_id"] for row in validated} == {str(seeded.test_id)}

    only_other = client.get(
        f"/api/v1/admin/questions?test_id={other.test_id}", headers=admin_headers()
    ).json()
    assert [row["id"] for row in only_other] == [str(other.questions[0])]

    bad = client.get("/api/v1/admin/questions?status=done", headers=admin_headers())
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "invalid_request"


def test_detail_returns_private_view(client: TestClient, db: Cursor) -> None:
    seeded = seed_questions(db, count=1, status="approved", validation=PASSED)

    response = client.get(f"/api/v1/admin/questions/{seeded.questions[0]}", headers=admin_headers())
    assert response.status_code == 200
    detail = response.json()
    assert detail["test_id"] == str(seeded.test_id)
    assert detail["test_status"] == "draft"
    assert detail["number"] == 1
    assert detail["correct_answer"] == "park"
    assert detail["accepted_answers"] == ["park", "the park"]
    assert detail["evidence"]["quote"] == QUOTE
    assert detail["validation"]["passed"] is True
    assert detail["group"]["type"] == "form_completion"
    assert detail["group"]["word_limit"] == {"max_words": 2, "allow_number": True}
    assert detail["audio_start_s"] == 7.0
    assert detail["audio_url"].startswith("/api/v1/audio/files/")
    assert "expires=" in detail["audio_url"] and "sig=" in detail["audio_url"]
    assert detail["transcript"] == [
        {"start_s": 0.0, "end_s": 30.0, "speaker": "1", "text": TRANSCRIPT_TEXT}
    ]


def test_missing_question_returns_404(client: TestClient) -> None:
    response = client.get(f"/api/v1/admin/questions/{uuid4()}", headers=admin_headers())
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


# ------------------------------------------------------------------ edit


def test_patch_edits_question_and_returns_to_validated(client: TestClient, db: Cursor) -> None:
    seeded = seed_questions(db, count=1, status="rejected", validation={"passed": False})
    question_id = seeded.questions[0]

    response = client.patch(
        f"/api/v1/admin/questions/{question_id}",
        headers=admin_headers(),
        json={
            "prompt": {"label": "Departure time"},
            "correct_answer": "9:15",
            "accepted_answers": ["9:15", "09:15", "quarter past nine"],
        },
    )
    assert response.status_code == 200
    detail = response.json()
    assert detail["prompt"] == {"label": "Departure time"}
    assert detail["correct_answer"] == "9:15"
    assert detail["accepted_answers"] == ["9:15", "09:15", "quarter past nine"]
    assert detail["status"] == "validated"
    assert detail["validation"] is None
    assert detail["reject_reason"] is None

    db.execute(
        "SELECT status, correct_answer, validation FROM questions WHERE id = %s",
        (question_id,),
    )
    row = db.fetchone()
    assert row is not None
    assert row["status"] == "validated"
    assert row["correct_answer"] == "9:15"
    assert row["validation"] is None


def test_patch_rejects_invalid_schema_without_writing(client: TestClient, db: Cursor) -> None:
    seeded = seed_questions(db, count=1)
    question_id = seeded.questions[0]

    response = client.patch(
        f"/api/v1/admin/questions/{question_id}",
        headers=admin_headers(),
        json={"correct_answer": "platform nine"},
    )
    # The old accepted_answers no longer contains the new key.
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"

    db.execute("SELECT correct_answer FROM questions WHERE id = %s", (question_id,))
    row = db.fetchone()
    assert row is not None and row["correct_answer"] == "park"


def test_patch_updates_group_options(client: TestClient, db: Cursor) -> None:
    _, question_id = seed_mcq(db)

    response = client.patch(
        f"/api/v1/admin/questions/{question_id}",
        headers=admin_headers(),
        json={
            "prompt": {"stem": "Which platform does the train leave from?"},
            "options": [
                {"key": "A", "text": "Platform 1"},
                {"key": "B", "text": "Platform 2"},
                {"key": "C", "text": "Platform 3"},
            ],
        },
    )
    assert response.status_code == 200
    detail = response.json()
    assert [option["text"] for option in detail["group"]["options"]] == [
        "Platform 1",
        "Platform 2",
        "Platform 3",
    ]
    db.execute(
        """SELECT options FROM question_groups
        WHERE id = (SELECT group_id FROM questions WHERE id = %s)""",
        (question_id,),
    )
    row = db.fetchone()
    assert row is not None and row["options"][2] == {"key": "C", "text": "Platform 3"}


def test_patch_rejects_options_for_text_group(client: TestClient, db: Cursor) -> None:
    seeded = seed_questions(db, count=1)
    response = client.patch(
        f"/api/v1/admin/questions/{seeded.questions[0]}",
        headers=admin_headers(),
        json={"options": [{"key": "A", "text": "Nope"}]},
    )
    assert response.status_code == 422


def test_patch_options_resets_other_approvals_in_the_group(client: TestClient, db: Cursor) -> None:
    _test_id, questions = seed_matching_group(db, count=4)
    edited = questions[-1]

    response = client.patch(
        f"/api/v1/admin/questions/{edited}",
        headers=admin_headers(),
        json={
            "options": [
                {"key": "A", "text": "Amended A"},
                {"key": "B", "text": "Amended B"},
                {"key": "C", "text": "Option C"},
                {"key": "D", "text": "Option D"},
                {"key": "E", "text": "Option E"},
            ]
        },
    )
    assert response.status_code == 200

    db.execute(
        """SELECT id, status, validation, reject_reason FROM questions
        WHERE group_id = (SELECT group_id FROM questions WHERE id = %s) ORDER BY number""",
        (edited,),
    )
    rows = db.fetchall()
    assert [row["status"] for row in rows] == ["validated"] * 4
    assert all(row["validation"] is None for row in rows)
    assert all(row["reject_reason"] is None for row in rows)


def test_patch_without_options_keeps_other_approvals(client: TestClient, db: Cursor) -> None:
    _test_id, questions = seed_matching_group(db, count=4)
    edited = questions[-1]

    response = client.patch(
        f"/api/v1/admin/questions/{edited}",
        headers=admin_headers(),
        json={"prompt": {"item": "Reworded item"}},
    )
    assert response.status_code == 200

    db.execute(
        """SELECT status FROM questions
        WHERE group_id = (SELECT group_id FROM questions WHERE id = %s) ORDER BY number""",
        (edited,),
    )
    statuses = [row["status"] for row in db.fetchall()]
    assert statuses == ["approved", "approved", "approved", "validated"]


# ------------------------------------------------------------------ approve


def test_approve_sets_status_approved(client: TestClient, db: Cursor) -> None:
    seeded = seed_questions(db, count=1, validation=PASSED)

    response = client.post(
        f"/api/v1/admin/questions/{seeded.questions[0]}/approve", headers=admin_headers()
    )
    assert response.status_code == 200
    assert response.json()["status"] == "approved"
    assert _status(db, seeded.questions[0]) == "approved"


def test_approve_fails_when_evidence_is_missing(client: TestClient, db: Cursor) -> None:
    seeded = seed_questions(db, count=1, validation=PASSED, quote="a sentence that is absent")

    response = client.post(
        f"/api/v1/admin/questions/{seeded.questions[0]}/approve", headers=admin_headers()
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"
    assert _status(db, seeded.questions[0]) == "validated"


def test_approve_fails_without_a_transcript(client: TestClient, db: Cursor) -> None:
    seeded = seed_questions(db, count=1, validation=PASSED, with_transcript=False)

    response = client.post(
        f"/api/v1/admin/questions/{seeded.questions[0]}/approve", headers=admin_headers()
    )
    assert response.status_code == 422
    assert _status(db, seeded.questions[0]) == "validated"


def test_approve_fails_when_validation_failed(client: TestClient, db: Cursor) -> None:
    failed = {
        "passed": False,
        "reasons": [{"code": "solver_mismatch", "detail": "solver answered 9:30"}],
        "solver_answer": "9:30",
        "confidence": 0.4,
    }
    seeded = seed_questions(db, count=1, validation=failed)

    response = client.post(
        f"/api/v1/admin/questions/{seeded.questions[0]}/approve", headers=admin_headers()
    )
    assert response.status_code == 422
    assert _status(db, seeded.questions[0]) == "validated"


def test_approve_fails_when_evidence_was_flagged(client: TestClient, db: Cursor) -> None:
    seeded = seed_questions(db, count=1, validation={"error": "evidence_not_found"})

    response = client.post(
        f"/api/v1/admin/questions/{seeded.questions[0]}/approve", headers=admin_headers()
    )
    assert response.status_code == 422


# ------------------------------------------------------------------ reject


def test_reject_stores_fixed_reason(client: TestClient, db: Cursor) -> None:
    seeded = seed_questions(db, count=1, status="validated")

    response = client.post(
        f"/api/v1/admin/questions/{seeded.questions[0]}/reject",
        headers=admin_headers(),
        json={"reason": "ambiguous"},
    )
    assert response.status_code == 200
    detail = response.json()
    assert detail["status"] == "rejected"
    assert detail["reject_reason"] == "ambiguous"
    assert _status(db, seeded.questions[0]) == "rejected"


def test_reject_rejects_unknown_reason(client: TestClient, db: Cursor) -> None:
    seeded = seed_questions(db, count=1)
    response = client.post(
        f"/api/v1/admin/questions/{seeded.questions[0]}/reject",
        headers=admin_headers(),
        json={"reason": "because"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"
    assert _status(db, seeded.questions[0]) == "validated"


# ------------------------------------------------------------------ publish


def test_publish_fails_with_unapproved_questions(client: TestClient, db: Cursor) -> None:
    seeded = seed_questions(db, count=40)
    # Approve all but one: a rejected/unvalidated question must block publication.
    db.execute(
        "UPDATE questions SET status = 'approved' WHERE test_id = %s AND id <> %s",
        (seeded.test_id, seeded.questions[-1]),
    )

    response = client.post(f"/api/v1/admin/tests/{seeded.test_id}/publish", headers=admin_headers())
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"

    db.execute("SELECT status FROM tests WHERE id = %s", (seeded.test_id,))
    row = db.fetchone()
    assert row is not None and row["status"] == "draft"


def test_publish_fails_without_forty_questions(client: TestClient, db: Cursor) -> None:
    seeded = seed_questions(db, count=39, status="approved")
    response = client.post(f"/api/v1/admin/tests/{seeded.test_id}/publish", headers=admin_headers())
    assert response.status_code == 422


def test_publish_succeeds_when_all_approved(client: TestClient, db: Cursor) -> None:
    seeded = seed_questions(db, count=40, status="approved")

    response = client.post(f"/api/v1/admin/tests/{seeded.test_id}/publish", headers=admin_headers())
    assert response.status_code == 200
    assert response.json() == {
        "id": str(seeded.test_id),
        "status": "published",
        "questions": 40,
        "approved": 40,
    }

    db.execute("SELECT status FROM tests WHERE id = %s", (seeded.test_id,))
    row = db.fetchone()
    assert row is not None and row["status"] == "published"

    # Publishing is idempotent.
    again = client.post(f"/api/v1/admin/tests/{seeded.test_id}/publish", headers=admin_headers())
    assert again.status_code == 200


def test_publish_missing_test_returns_404(client: TestClient) -> None:
    response = client.post(f"/api/v1/admin/tests/{uuid4()}/publish", headers=admin_headers())
    assert response.status_code == 404


def test_published_test_cannot_be_edited(client: TestClient, db: Cursor) -> None:
    seeded = seed_questions(db, count=1, status="approved")
    db.execute("UPDATE tests SET status = 'published' WHERE id = %s", (seeded.test_id,))

    patch = client.patch(
        f"/api/v1/admin/questions/{seeded.questions[0]}",
        headers=admin_headers(),
        json={"correct_answer": "park"},
    )
    approve = client.post(
        f"/api/v1/admin/questions/{seeded.questions[0]}/approve", headers=admin_headers()
    )
    reject = client.post(
        f"/api/v1/admin/questions/{seeded.questions[0]}/reject",
        headers=admin_headers(),
        json={"reason": "ambiguous"},
    )
    assert [patch.status_code, approve.status_code, reject.status_code] == [422, 422, 422]
