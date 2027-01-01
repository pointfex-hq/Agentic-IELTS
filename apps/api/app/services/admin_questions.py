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
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.deps import Cursor
from app.errors import ApiError, ErrorCode
from app.schemas.http import Module, TranscriptLine
from listening_core.schemas.question_bank import (
    Evidence,
    Option,
    Question,
    QuestionGroup,
    QuestionStatus,
    QuestionType,
    TextEvidence,
    WordLimit,
    is_text_answer,
)
from listening_core.schemas.reading import PassagePublic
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
                    "module": "listening",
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
    module: Module = "listening"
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
    module: Module = "listening"
    section_no: int
    group_id: UUID
    number: int
    type: QuestionType
    prompt: dict[str, Any]
    correct_answer: str | list[str]
    accepted_answers: list[str]
    evidence: Evidence | TextEvidence
    passage: PassagePublic | None = Field(
        default=None,
        description="Complete ordered Reading passage. Null for Listening or an unlinked section.",
    )
    evidence_paragraph_text: str | None = Field(
        default=None,
        description="Text of the passage paragraph named in Reading text evidence.",
    )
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
        description="Audio position to start playback at (evidence - 3 s); 0.0 for Reading."
    )


class AdminTextEvidencePatch(BaseModel):
    """Editable Reading text evidence; character offsets are recomputed from the paragraph."""

    model_config = ConfigDict(extra="forbid")

    paragraph: str = Field(min_length=1)
    quote: str = Field(min_length=1)
    role: Literal["supports", "contradicts", "anchor"] | None = None
    start_char: int | None = None
    end_char: int | None = None


class AdminQuestionPatch(BaseModel):
    """Editable fields of a question. ``options`` edits the shared group."""

    model_config = ConfigDict(extra="forbid")

    prompt: dict[str, Any] | None = None
    correct_answer: str | list[str] | None = None
    accepted_answers: list[str] | None = None
    options: list[Option] | None = None
    evidence: AdminTextEvidencePatch | None = None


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
       t.title AS test_title, t.status AS test_status, t.module,
       s.section_no, s.audio_id, a.storage_key, s.passage_id, p.texts AS passage_texts,
       p.title AS passage_title, p.section_no AS passage_section_no, p.glossary AS passage_glossary,
       g.type::text AS group_type, g.instructions, g.word_limit, g.options,
       g.n_correct, g.allow_reuse, g.image_key, g.template
FROM questions q
JOIN tests t ON t.id = q.test_id
JOIN question_groups g ON g.id = q.group_id
JOIN sections s ON s.id = g.section_id
LEFT JOIN audios a ON a.id = s.audio_id
LEFT JOIN passages p ON p.id = s.passage_id
WHERE q.id = %s
"""

_GROUP_QUESTIONS_SQL = """
SELECT q.id, q.number, g.type::text AS type, q.prompt, q.correct_answer,
       q.accepted_answers, q.evidence, q.distractor_note, q.difficulty, q.status,
       t.module
FROM questions q
JOIN tests t ON t.id = q.test_id
JOIN question_groups g ON g.id = q.group_id
WHERE q.group_id = %s ORDER BY q.number
"""

_SUMMARY_SQL = """
SELECT q.id, q.test_id, t.title AS test_title, t.module, s.section_no, q.group_id, q.number,
       g.type::text AS type, q.status, q.prompt
FROM questions q
JOIN tests t ON t.id = q.test_id
JOIN question_groups g ON g.id = q.group_id
JOIN sections s ON s.id = g.section_id
{where}
ORDER BY t.title, q.number
"""

ALL_STATUSES: frozenset[str] = frozenset({"draft", "validated", "approved", "rejected"})
ALL_MODULES: frozenset[str] = frozenset({"listening", "reading"})


def list_questions(
    db: Cursor,
    *,
    module: str = "listening",
    status: str | None = None,
    test_id: UUID | None = None,
) -> list[AdminQuestionSummary]:
    """Queue rows, filtered by module and optionally by status and test."""
    if module not in ALL_MODULES:
        raise ApiError(422, ErrorCode.INVALID_REQUEST)
    if status is not None and status not in ALL_STATUSES:
        raise ApiError(422, ErrorCode.INVALID_REQUEST)
    clauses: list[str] = ["t.module = %s"]
    params: list[Any] = [module]
    if status is not None:
        clauses.append("q.status = %s")
        params.append(status)
    if test_id is not None:
        clauses.append("q.test_id = %s")
        params.append(test_id)
    where = f"WHERE {' AND '.join(clauses)}"
    db.execute(_SUMMARY_SQL.format(where=where), tuple(params))
    return [AdminQuestionSummary.model_validate(row) for row in db.fetchall()]


def question_detail(
    db: Cursor,
    question_id: UUID,
    sign_audio: Callable[[str], str] | None = None,
) -> AdminQuestionDetail:
    """Full private view: transcript/audio for Listening, complete passage for Reading."""
    row = _detail_row(db, question_id)
    question, evidence = _parse_question_and_evidence(row)
    is_reading = row["module"] == "reading"

    passage = None
    if is_reading:
        assert isinstance(evidence, TextEvidence)
        if row["passage_id"] is not None:
            passage = PassagePublic.model_validate(
                {
                    "id": row["passage_id"],
                    "section_no": row["passage_section_no"],
                    "title": row["passage_title"],
                    "texts": row["passage_texts"],
                    "glossary": row["passage_glossary"],
                }
            )
        paragraph_text = _find_paragraph_text(row.get("passage_texts"), evidence.paragraph)
        transcript_lines: list[TranscriptLine] = []
        audio_url: str | None = None
        audio_start_s = 0.0
    else:
        assert isinstance(evidence, Evidence)
        paragraph_text = None
        transcript = _load_transcript(db, row["audio_id"]) if row["audio_id"] is not None else None
        window = (
            get_window(transcript, evidence.start_s, evidence.end_s)
            if transcript is not None
            else []
        )
        transcript_lines = [
            TranscriptLine(start_s=s.start_s, end_s=s.end_s, speaker=s.speaker, text=s.text)
            for s in window
        ]
        audio_url = (
            sign_audio(row["storage_key"])
            if sign_audio is not None and row["storage_key"] is not None
            else None
        )
        audio_start_s = max(0.0, evidence.start_s - 3.0)

    return AdminQuestionDetail(
        id=question.id,
        test_id=row["test_id"],
        test_title=row["test_title"],
        test_status=row["test_status"],
        module=row["module"],
        section_no=row["section_no"],
        group_id=row["group_id"],
        number=question.number or 0,
        type=question.type,
        prompt=question.prompt,
        correct_answer=question.correct_answer,
        accepted_answers=question.accepted_answers,
        evidence=evidence,
        passage=passage,
        evidence_paragraph_text=paragraph_text,
        distractor_note=question.distractor_note,
        difficulty=question.difficulty,
        status=question.status,
        validation=_report(row["validation"]),
        reject_reason=row["reject_reason"],
        group=_admin_group(row),
        transcript=transcript_lines,
        audio_url=audio_url,
        audio_start_s=audio_start_s,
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

    is_reading = row["module"] == "reading"
    group_type = QuestionType(row["group_type"])
    if "options" in updates and is_text_answer(group_type):
        raise ApiError(422, ErrorCode.INVALID_REQUEST)
    if "evidence" in updates and not is_reading:
        raise ApiError(422, ErrorCode.INVALID_REQUEST)

    current, current_evidence = _parse_question_and_evidence(row)
    new_evidence: Evidence | TextEvidence = current_evidence
    if "evidence" in updates:
        if patch.evidence is None or not isinstance(current_evidence, TextEvidence):
            raise ApiError(422, ErrorCode.INVALID_REQUEST)
        new_evidence = _recompute_text_evidence(
            row.get("passage_texts"), patch.evidence, current_role=current_evidence.role
        )

    try:
        question = Question.model_validate(
            {
                **current.model_dump(mode="json"),
                "prompt": updates.get("prompt", current.prompt),
                "correct_answer": updates.get("correct_answer", current.correct_answer),
                "accepted_answers": updates.get("accepted_answers", current.accepted_answers),
                "evidence": new_evidence.model_dump(mode="json"),
            }
        )
    except ValidationError as exc:
        raise ApiError(422, ErrorCode.INVALID_REQUEST) from exc
    options = updates.get("options", row["options"])
    options_changed = "options" in updates and not _same_options(row["options"], options)
    _validated_group(db, row, question, options)

    db.execute(
        """UPDATE questions
        SET prompt = %s, correct_answer = %s, accepted_answers = %s, evidence = %s,
            status = 'validated', validation = NULL, reject_reason = NULL, updated_at = now()
        WHERE id = %s""",
        (
            json.dumps(question.prompt),
            json.dumps(question.correct_answer),
            json.dumps(question.accepted_answers),
            json.dumps(new_evidence.model_dump(mode="json")),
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
    question, evidence = _parse_question_and_evidence(row)
    _validated_group(db, row, question, row["options"])

    if row["module"] == "reading":
        assert isinstance(evidence, TextEvidence)
        if (
            _find_quote_in_paragraph(row.get("passage_texts"), evidence.paragraph, evidence.quote)
            is None
        ):
            raise ApiError(422, ErrorCode.INVALID_REQUEST)
    else:
        assert isinstance(evidence, Evidence)
        transcript = _load_transcript(db, row["audio_id"]) if row["audio_id"] is not None else None
        if transcript is None or find_quote(transcript, evidence.quote) is None:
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
    """Publish a test once all 40 questions are approved (plus 3 fitting passages for Reading)."""
    db.execute("SELECT id, status, module FROM tests WHERE id = %s", (test_id,))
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
        if test["module"] == "reading":
            _check_reading_publishable(db, test_id, total, approved)
        elif total != 40 or approved != total:
            raise ApiError(422, ErrorCode.INVALID_REQUEST)
        db.execute(
            "UPDATE tests SET status = 'published', updated_at = now() WHERE id = %s",
            (test_id,),
        )
    return AdminPublication(id=test_id, status="published", questions=total, approved=approved)


def _check_reading_publishable(db: Cursor, test_id: UUID, total: int, approved: int) -> None:
    db.execute(
        "SELECT number, status FROM questions WHERE test_id = %s ORDER BY number",
        (test_id,),
    )
    q_rows = db.fetchall()
    approved_numbers = {
        int(q["number"]) for q in q_rows if q["status"] == "approved" and q["number"] is not None
    }
    missing_numbers = [n for n in range(1, 41) if n not in approved_numbers]

    db.execute(
        """SELECT s.section_no, s.passage_id, t.exam_type,
        p.exam_type AS passage_exam_type, p.section_no AS passage_section_no
        FROM sections s JOIN tests t ON t.id = s.test_id
        LEFT JOIN passages p ON p.id = s.passage_id
        WHERE s.test_id = %s ORDER BY s.section_no""",
        (test_id,),
    )
    sections = db.fetchall()
    linked_passages = sum(1 for s in sections if s["passage_id"] is not None)
    problems: list[str] = []
    if total != 40 or approved != 40 or missing_numbers:
        numbers_text = ", ".join(str(n) for n in missing_numbers)
        problems.append(f"missing or unapproved questions: {numbers_text}")
    if len(sections) != 3 or linked_passages != 3:
        problems.append(f"expected 3 linked passages, found {linked_passages}")
    problems.extend(_reading_section_problems(sections))
    if problems:
        raise ApiError(
            422,
            ErrorCode.INVALID_REQUEST,
            message=f"Reading test cannot be published: {'; '.join(problems)}.",
        )


def _reading_section_problems(sections: list[dict[str, Any]]) -> list[str]:
    """Section and passage rules of ``ReadingTestContent`` that the database does not enforce."""
    problems: list[str] = []
    section_nos = [int(s["section_no"]) for s in sections]
    if section_nos != [1, 2, 3]:
        found = ", ".join(str(n) for n in section_nos) or "none"
        problems.append(f"sections must be numbered 1, 2, 3, found {found}")

    linked: dict[UUID, list[int]] = {}
    for section in sections:
        if section["passage_id"] is None:
            continue
        number = int(section["section_no"])
        linked.setdefault(section["passage_id"], []).append(number)
        if section["passage_exam_type"] != section["exam_type"]:
            problems.append(
                f"section {number} has a passage for exam type {section['passage_exam_type']}, "
                f"expected {section['exam_type']}"
            )
        if section["passage_section_no"] != number:
            problems.append(
                f"section {number} has a passage written for section "
                f"{section['passage_section_no']}"
            )
    for numbers in linked.values():
        if len(numbers) > 1:
            numbers_text = ", ".join(str(n) for n in numbers)
            problems.append(f"the same passage is linked to sections {numbers_text}")
    return problems


def _detail_row(db: Cursor, question_id: UUID) -> dict[str, Any]:
    db.execute(_DETAIL_SQL, (question_id,))
    row = db.fetchone()
    if row is None:
        raise ApiError(404, ErrorCode.NOT_FOUND)
    return row


def _ensure_mutable(row: dict[str, Any]) -> None:
    if row["test_status"] == "published":
        raise ApiError(422, ErrorCode.INVALID_REQUEST)


def _parse_question_and_evidence(row: dict[str, Any]) -> tuple[Question, Evidence | TextEvidence]:
    """Validate a question row and ensure its evidence kind matches its module."""
    is_reading = row.get("module") == "reading"
    try:
        question = Question.model_validate(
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
    if is_reading and not isinstance(question.evidence, TextEvidence):
        raise ApiError(422, ErrorCode.INVALID_REQUEST)
    if not is_reading and not isinstance(question.evidence, Evidence):
        raise ApiError(422, ErrorCode.INVALID_REQUEST)
    return question, question.evidence


def _find_paragraph_text(passage_texts: Any, label: str) -> str | None:
    if not isinstance(passage_texts, list):
        return None
    for text_block in passage_texts:
        if not isinstance(text_block, dict):
            continue
        paragraphs = text_block.get("paragraphs")
        if not isinstance(paragraphs, list):
            continue
        for para in paragraphs:
            if isinstance(para, dict) and para.get("label") == label:
                text = para.get("text")
                return text if isinstance(text, str) else None
    return None


def _find_quote_in_paragraph(
    passage_texts: Any, paragraph: str, quote: str
) -> tuple[int, int] | None:
    """Locate ``quote`` as an exact substring of the named paragraph.

    TODO(R-21): replace with ``listening_core.reading.quotes.find_quote`` once R-21 merges.
    """
    text = _find_paragraph_text(passage_texts, paragraph)
    if text is None or not quote:
        return None
    start = text.find(quote)
    if start < 0:
        return None
    return start, start + len(quote)


def _recompute_text_evidence(
    passage_texts: Any,
    patch: AdminTextEvidencePatch,
    *,
    current_role: Literal["supports", "contradicts", "anchor"],
) -> TextEvidence:
    span = _find_quote_in_paragraph(passage_texts, patch.paragraph, patch.quote)
    if span is None:
        raise ApiError(422, ErrorCode.INVALID_REQUEST)
    start_char, end_char = span
    try:
        return TextEvidence(
            paragraph=patch.paragraph,
            start_char=start_char,
            end_char=end_char,
            quote=patch.quote,
            role=current_role if patch.role is None else patch.role,
        )
    except ValidationError as exc:
        raise ApiError(422, ErrorCode.INVALID_REQUEST) from exc


def _group_questions(db: Cursor, group_id: UUID) -> list[Question]:
    db.execute(_GROUP_QUESTIONS_SQL, (group_id,))
    return [_parse_question_and_evidence(row)[0] for row in db.fetchall()]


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
