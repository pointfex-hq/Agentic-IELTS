"""Validate a batch before writing any rows. Caller owns the DB transaction."""

import json
import unicodedata
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from listening_core.schemas.question_bank import QuestionType, is_text_answer


class AnswerError(ValueError):
    def __init__(self, code: str, status: int = 422, question_id: UUID | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.status = status
        self.question_id = question_id


class AnswerCursor(Protocol):
    def execute(self, query: str, params: tuple[object, ...]) -> object: ...
    def fetchone(self) -> dict[str, Any] | None: ...


def validate_response(
    kind: QuestionType, options: set[str], payload: dict[str, object]
) -> dict[str, str]:
    key = "text" if is_text_answer(kind) else "choice"
    value = payload.get(key)
    if set(payload) != {key} or not isinstance(value, str):
        raise AnswerError("invalid_answer_payload")
    if key == "choice":
        if value not in options:
            raise AnswerError("invalid_answer_payload")
    else:
        if any(unicodedata.category(c) == "Cc" for c in value):
            raise AnswerError("invalid_answer_payload")
        value = value.strip()
        if len(value) > 200:
            raise AnswerError("invalid_answer_payload")
    return {key: value}


def save_batch(
    db: AnswerCursor,
    attempt_id: UUID,
    user_id: UUID,
    answers: Sequence[tuple[UUID, dict[str, object]]],
    editable: Callable[[int], bool],
) -> dict[UUID, datetime]:
    if not 1 <= len(answers) <= 40 or len({q for q, _ in answers}) != len(answers):
        raise AnswerError("invalid_answer_payload")
    db.execute(
        "SELECT user_id,test_id,status,section_nos FROM attempts WHERE id=%s FOR UPDATE",
        (attempt_id,),
    )
    attempt = db.fetchone()
    if attempt is None:
        raise AnswerError("attempt_not_found", 404)
    if attempt["user_id"] != user_id:
        raise AnswerError("forbidden", 403)
    if attempt["status"] != "in_progress":
        raise AnswerError("attempt_already_submitted", 409)
    validated = []
    for question_id, payload in answers:
        db.execute(
            """SELECT g.type,g.options,s.section_no FROM questions q
            JOIN question_groups g ON g.id=q.group_id JOIN sections s ON s.id=g.section_id
            WHERE q.id=%s AND s.test_id=%s AND s.section_no=ANY(%s)""",
            (question_id, attempt["test_id"], attempt["section_nos"]),
        )
        question = db.fetchone()
        if question is None:
            raise AnswerError("invalid_answer_payload", 422, question_id)
        if not editable(question["section_no"]):
            raise AnswerError("deadline_passed", 409, question_id)
        try:
            response = validate_response(
                QuestionType(question["type"]),
                {o["key"] for o in question["options"] or []},
                payload,
            )
        except AnswerError as exc:
            raise AnswerError(exc.code, exc.status, question_id) from exc
        validated.append((question_id, response))
    saved = {}
    for question_id, response in validated:
        db.execute(
            """INSERT INTO answers(attempt_id,question_id,response,saved_at)
            VALUES (%s,%s,%s::jsonb,now()) ON CONFLICT (attempt_id,question_id) DO UPDATE
            SET response=EXCLUDED.response,saved_at=CASE WHEN answers.response=EXCLUDED.response
            THEN answers.saved_at ELSE EXCLUDED.saved_at END RETURNING saved_at""",
            (attempt_id, question_id, json.dumps(response)),
        )
        row = db.fetchone()
        assert row is not None
        saved[question_id] = row["saved_at"]
    return saved
