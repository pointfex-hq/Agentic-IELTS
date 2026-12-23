"""Admin question-bank operations for the review tool (MASTER_CONTEXT §5, §7, §9).

This module owns the private admin view and the review workflow. Learner routes never
import it, so answer keys, evidence and validation reports stay behind ``X-Admin-Key``.

Status rules (recorded under Assumptions in the PR):
- editing a question invalidates its old solver report and returns it to ``validated``;
- approve requires a valid schema, evidence still found by ``find_quote`` and no failed
  validator report;
- a test can be published only when it has exactly 40 questions and all are approved.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.deps import Cursor
from app.errors import ApiError, ErrorCode
from app.schemas.http import TranscriptLine
from listening_core.schemas.question_bank import (
    Evidence,
    Option,
    Question,
    QuestionGroup,
    QuestionStatus,
    QuestionType,
    WordLimit,
    is_text_answer,
)
from listening_core.schemas.transcript import Transcript
from listening_core.transcripts import find_quote, get_window


# Fixed reviewer reasons. They mirror the validator's ``RejectCode`` (L-16); the contract
# does not own a shared list yet, so the API keeps its own copy.
# TODO(L-20): import the shared fixed list when it lands instead of duplicating it here.
class AdminRejectReason(StrEnum):
    SOLVER_MISMATCH = "solver_mismatch"
    AMBIGUOUS = "ambiguous"
    EVIDENCE_NOT_FOUND = "evidence_not_found"
    ANSWER_VIOLATES_WORD_LIMIT = "answer_violates_word_limit"
    COPIES_TRANSCRIPT = "copies_transcript"
    DUPLICATE_ANSWER_IN_GROUP = "duplicate_answer_in_group"
    OPTION_BALANCE = "option_balance"


class AdminQuestionSummary(BaseModel):
    """One queue row. Enough to pick a question; the full view is a separate call."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": "c3d4e5f6-a7b8-4c9d-8e0f-1a2b3c4d5e6f",
                    "test_id": "2b6c1f0e-7d4a-4e1b-8c3d-5a6b7c8d9e0f",
                    "test_title": "Harbour city transport",
                    "section_no": 1,
                    "group_id": "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d",
                    "number": 1,
                    "type": "form_completion",
                    "status": "validated",
                    "prompt": {"label": "Surname"},
                }
            ]
        }
    )

    id: UUID
    test_id: UUID
    test_title: str
    section_no: int
    group_id: UUID
    number: int
    type: QuestionType
    status: QuestionStatus
    prompt: dict[str, Any]


class AdminGroup(BaseModel):
    type: QuestionType
    instructions: str
    word_limit: WordLimit | None
    options: list[Option] | None
    n_correct: int | None
    allow_reuse: bool
    image_key: str | None
    template: str | None


class AdminQuestionDetail(BaseModel):
    """Full private view: everything a reviewer needs to fix and decide a question."""

    id: UUID
    test_id: UUID
    test_title: str
    test_status: str
    section_no: int
    group_id: UUID
    number: int
    type: QuestionType
    prompt: dict[str, Any]
    correct_answer: str | list[str]
    accepted_answers: list[str]
    evidence: Evidence
    distractor_note: str | None
    difficulty: int
    status: QuestionStatus
    validation: dict[str, Any] | None = Field(
        default=None, description="Validator report from L-16 (``passed``, ``reasons``)."
    )
    reject_reason: str | None
    group: AdminGroup
    transcript: list[TranscriptLine] = Field(
        description="Transcript window around the evidence (±20 s, MASTER_CONTEXT §5)."
    )
    audio_url: str | None = Field(
        default=None, description="Short-lived signed URL for the section audio."
    )
    audio_start_s: float = Field(
        description="Audio position to start playback at (evidence - 3 s)."
    )


class AdminQuestionPatch(BaseModel):
    """Editable fields of a question. ``options`` edits the shared group."""

    model_config = ConfigDict(extra="forbid")

    prompt: dict[str, Any] | None = None
    correct_answer: str | list[str] | None = None
    accepted_answers: list[str] | None = None
    options: list[Option] | None = None


class AdminRejectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: AdminRejectReason


class AdminPublication(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": "2b6c1f0e-7d4a-4e1b-8c3d-5a6b7c8d9e0f",
                    "status": "published",
                    "questions": 40,
                    "approved": 40,
                }
            ]
        }
    )

    id: UUID
    status: str
    questions: int
    approved: int


_DETAIL_SQL = """
SELECT q.id, q.test_id, q.group_id, q.number, g.type::text AS type, q.prompt,
       q.correct_answer, q.accepted_answers, q.evidence, q.distractor_note,
       q.difficulty, q.status, q.validation, q.reject_reason,
       t.title AS test_title, t.status AS test_status,
       s.section_no, s.audio_id, a.storage_key,
       g.type::text AS group_type, g.instructions, g.word_limit, g.options,
       g.n_correct, g.allow_reuse, g.image_key, g.template
FROM questions q
JOIN tests t ON t.id = q.test_id
JOIN question_groups g ON g.id = q.group_id
JOIN sections s ON s.id = g.section_id
JOIN audios a ON a.id = s.audio_id
WHERE q.id = %s
"""

_GROUP_QUESTIONS_SQL = """
SELECT q.id, q.number, g.type::text AS type, q.prompt, q.correct_answer,
       q.accepted_answers, q.evidence, q.distractor_note, q.difficulty, q.status
FROM questions q JOIN question_groups g ON g.id = q.group_id
WHERE q.group_id = %s ORDER BY q.number
"""

_SUMMARY_SQL = """
SELECT q.id, q.test_id, t.title AS test_title, s.section_no, q.group_id, q.number,
       g.type::text AS type, q.status, q.prompt
FROM questions q
JOIN tests t ON t.id = q.test_id
JOIN question_groups g ON g.id = q.group_id
JOIN sections s ON s.id = g.section_id
{where}
ORDER BY t.title, q.number
"""

ALL_STATUSES: frozenset[str] = frozenset({"draft", "validated", "approved", "rejected"})


def list_questions(
    db: Cursor, *, status: str | None = None, test_id: UUID | None = None
) -> list[AdminQuestionSummary]:
    """Queue rows, optionally filtered by status and test."""
    if status is not None and status not in ALL_STATUSES:
        raise ApiError(422, ErrorCode.INVALID_REQUEST)
    clauses: list[str] = []
    params: list[Any] = []
    if status is not None:
        clauses.append("q.status = %s")
        params.append(status)
    if test_id is not None:
        clauses.append("q.test_id = %s")
        params.append(test_id)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    db.execute(_SUMMARY_SQL.format(where=where), tuple(params))
    return [AdminQuestionSummary.model_validate(row) for row in db.fetchall()]


def question_detail(
    db: Cursor,
    question_id: UUID,
    sign_audio: Callable[[str], str] | None = None,
) -> AdminQuestionDetail:
    """Full private view, including the transcript window and a signed audio URL."""
    row = _detail_row(db, question_id)
    question = _question(row)
    evidence = _audio_evidence(question)
    transcript = _load_transcript(db, row["audio_id"])
    window = (
        get_window(transcript, evidence.start_s, evidence.end_s) if transcript is not None else []
    )
    return AdminQuestionDetail(
        id=question.id,
        test_id=row["test_id"],
        test_title=row["test_title"],
        test_status=row["test_status"],
        section_no=row["section_no"],
        group_id=row["group_id"],
        number=question.number or 0,
        type=question.type,
        prompt=question.prompt,
        correct_answer=question.correct_answer,
        accepted_answers=question.accepted_answers,
        evidence=evidence,
        distractor_note=question.distractor_note,
        difficulty=question.difficulty,
        status=question.status,
        validation=_report(row["validation"]),
        reject_reason=row["reject_reason"],
        group=_admin_group(row),
        transcript=[
            TranscriptLine(start_s=s.start_s, end_s=s.end_s, speaker=s.speaker, text=s.text)
            for s in window
        ],
        audio_url=sign_audio(row["storage_key"]) if sign_audio is not None else None,
        audio_start_s=max(0.0, evidence.start_s - 3.0),
    )


def patch_question(
    db: Cursor,
    question_id: UUID,
    patch: AdminQuestionPatch,
    sign_audio: Callable[[str], str] | None = None,
) -> AdminQuestionDetail:
    """Apply reviewer edits, re-validate the whole group, and return to ``validated``."""
    row = _detail_row(db, question_id)
    _ensure_mutable(row)
    updates = patch.model_dump(exclude_unset=True)
    if not updates:
        raise ApiError(422, ErrorCode.INVALID_REQUEST)

    group_type = QuestionType(row["group_type"])
    if "options" in updates and is_text_answer(group_type):
        raise ApiError(422, ErrorCode.INVALID_REQUEST)

    current = _question(row)
    try:
        question = Question.model_validate(
            {
                **current.model_dump(mode="json"),
                "prompt": updates.get("prompt", current.prompt),
                "correct_answer": updates.get("correct_answer", current.correct_answer),
                "accepted_answers": updates.get("accepted_answers", current.accepted_answers),
            }
        )
    except ValidationError as exc:
        raise ApiError(422, ErrorCode.INVALID_REQUEST) from exc
    options = updates.get("options", row["options"])
    options_changed = "options" in updates and not _same_options(row["options"], options)
    _validated_group(db, row, question, options)

    db.execute(
        """UPDATE questions
        SET prompt = %s, correct_answer = %s, accepted_answers = %s,
            status = 'validated', validation = NULL, reject_reason = NULL, updated_at = now()
        WHERE id = %s""",
        (
            json.dumps(question.prompt),
            json.dumps(question.correct_answer),
            json.dumps(question.accepted_answers),
            question_id,
        ),
    )
    if "options" in updates:
        db.execute(
            "UPDATE question_groups SET options = %s, updated_at = now() WHERE id = %s",
            (json.dumps(options) if options is not None else None, row["group_id"]),
        )
        if options_changed:
            # The group's options are shared, so every sibling was approved against text
            # that nobody has re-checked. Send them back for review too.
            db.execute(
                """UPDATE questions
                SET status = 'validated', validation = NULL, reject_reason = NULL,
                    updated_at = now()
                WHERE group_id = %s AND id <> %s""",
                (row["group_id"], question_id),
            )
    return question_detail(db, question_id, sign_audio)


def approve_question(
    db: Cursor,
    question_id: UUID,
    sign_audio: Callable[[str], str] | None = None,
) -> AdminQuestionDetail:
    """Approve only when the schema is valid, evidence is found and validation passed."""
    row = _detail_row(db, question_id)
    _ensure_mutable(row)
    question = _question(row)
    _validated_group(db, row, question, row["options"])

    transcript = _load_transcript(db, row["audio_id"])
    if transcript is None or find_quote(transcript, question.evidence.quote) is None:
        raise ApiError(422, ErrorCode.INVALID_REQUEST)
    if _validation_failed(row["validation"]):
        raise ApiError(422, ErrorCode.INVALID_REQUEST)

    db.execute(
        """UPDATE questions SET status = 'approved', reject_reason = NULL, updated_at = now()
        WHERE id = %s""",
        (question_id,),
    )
    return question_detail(db, question_id, sign_audio)


def reject_question(
    db: Cursor,
    question_id: UUID,
    reason: AdminRejectReason,
    sign_audio: Callable[[str], str] | None = None,
) -> AdminQuestionDetail:
    """Reject with one of the fixed reviewer reasons."""
    row = _detail_row(db, question_id)
    _ensure_mutable(row)
    db.execute(
        """UPDATE questions SET status = 'rejected', reject_reason = %s, updated_at = now()
        WHERE id = %s""",
        (reason.value, question_id),
    )
    return question_detail(db, question_id, sign_audio)


def publish_test(db: Cursor, test_id: UUID) -> AdminPublication:
    """Publish a test once exactly 40 questions exist and every one is approved."""
    db.execute("SELECT id, status FROM tests WHERE id = %s", (test_id,))
    test = db.fetchone()
    if test is None:
        raise ApiError(404, ErrorCode.NOT_FOUND)

    db.execute(
        """SELECT count(*) AS total,
        count(*) FILTER (WHERE status = 'approved') AS approved
        FROM questions WHERE test_id = %s""",
        (test_id,),
    )
    counts = db.fetchone()
    total = int(counts["total"]) if counts is not None else 0
    approved = int(counts["approved"]) if counts is not None else 0
    if test["status"] != "published":
        if total != 40 or approved != total:
            raise ApiError(422, ErrorCode.INVALID_REQUEST)
        db.execute(
            "UPDATE tests SET status = 'published', updated_at = now() WHERE id = %s",
            (test_id,),
        )
    return AdminPublication(id=test_id, status="published", questions=total, approved=approved)


def _detail_row(db: Cursor, question_id: UUID) -> dict[str, Any]:
    db.execute(_DETAIL_SQL, (question_id,))
    row = db.fetchone()
    if row is None:
        raise ApiError(404, ErrorCode.NOT_FOUND)
    return row


def _ensure_mutable(row: dict[str, Any]) -> None:
    if row["test_status"] == "published":
        raise ApiError(422, ErrorCode.INVALID_REQUEST)


def _question(row: dict[str, Any]) -> Question:
    try:
        return Question.model_validate(
            {
                "id": row["id"],
                "number": row["number"],
                "type": row["type"],
                "prompt": row["prompt"],
                "correct_answer": row["correct_answer"],
                "accepted_answers": row["accepted_answers"],
                "evidence": row["evidence"],
                "distractor_note": row["distractor_note"],
                "difficulty": row["difficulty"],
                "status": row["status"],
            }
        )
    except ValidationError as exc:
        raise ApiError(422, ErrorCode.INVALID_REQUEST) from exc


def _audio_evidence(question: Question) -> Evidence:
    """Audio evidence of a Listening question; text evidence is unreadable here until R-38."""
    if not isinstance(question.evidence, Evidence):
        raise ApiError(422, ErrorCode.INVALID_REQUEST)
    return question.evidence


def _group_questions(db: Cursor, group_id: UUID) -> list[Question]:
    db.execute(_GROUP_QUESTIONS_SQL, (group_id,))
    return [_question(row) for row in db.fetchall()]


def _validated_group(
    db: Cursor,
    row: dict[str, Any],
    question: Question,
    options: list[dict[str, Any]] | None,
) -> QuestionGroup:
    questions = [q for q in _group_questions(db, row["group_id"]) if q.id != question.id]
    questions.append(question)
    questions.sort(key=lambda q: q.number or 0)
    try:
        return QuestionGroup.model_validate(
            {
                "id": row["group_id"],
                "type": row["group_type"],
                "instructions": row["instructions"],
                "word_limit": row["word_limit"],
                "options": options,
                "n_correct": row["n_correct"],
                "allow_reuse": row["allow_reuse"],
                "image_key": row["image_key"],
                "template": row["template"],
                "questions": [q.model_dump(mode="json") for q in questions],
            }
        )
    except ValidationError as exc:
        raise ApiError(422, ErrorCode.INVALID_REQUEST) from exc


def _admin_group(row: dict[str, Any]) -> AdminGroup:
    return AdminGroup(
        type=QuestionType(row["group_type"]),
        instructions=row["instructions"],
        word_limit=row["word_limit"],
        options=row["options"],
        n_correct=row["n_correct"],
        allow_reuse=row["allow_reuse"],
        image_key=row["image_key"],
        template=row["template"],
    )


def _load_transcript(db: Cursor, audio_id: UUID) -> Transcript | None:
    db.execute("SELECT segments, source FROM transcripts WHERE audio_id = %s", (audio_id,))
    row = db.fetchone()
    if row is None:
        return None
    try:
        return Transcript.model_validate(
            {"audio_id": audio_id, "source": row["source"], "segments": row["segments"]}
        )
    except ValidationError:
        return None


def _report(value: Any) -> dict[str, Any] | None:
    return value if isinstance(value, dict) else None


def _same_options(before: Any, after: Any) -> bool:
    """Compare JSONB options by value, so an unchanged form submit does not reset siblings."""
    return json.dumps(before, sort_keys=True) == json.dumps(after, sort_keys=True)


def _validation_failed(report: Any) -> bool:
    """A report blocks approval when it failed or flagged evidence.

    A report without ``passed`` is the L-15 key-extraction note (``notes`` or ``error``),
    not a validator verdict, so only an explicit failure or error blocks approval.
    """
    if not report:
        return False
    if not isinstance(report, dict):
        return True
    if report.get("error"):
        return True
    return report.get("passed") is False
