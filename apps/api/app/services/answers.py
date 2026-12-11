"""Answer autosave (L-24). The whole batch is validated before any row is written.

All-or-nothing: if any item fails, nothing is saved and every failing item is
reported in ``error.items``. The caller owns the transaction.
"""

import json
import unicodedata
from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from app.deps import Cursor
from app.errors import ApiError, ErrorCode, ItemFailure
from app.services import modes
from app.services.sessions import owned_attempt
from listening_core.schemas.answers import ChoiceAnswer, TextAnswer
from listening_core.schemas.question_bank import QuestionType, is_text_answer

Answer = TextAnswer | ChoiceAnswer


def normalize_response(kind: QuestionType, options: set[str], answer: Answer) -> dict[str, str]:
    """Return the stored form, or raise ValueError if it does not fit the question type.

    An empty answer clears the question (MASTER_CONTEXT §6): ``{"text": ""}`` or
    ``{"choice": ""}`` is stored as it is and graded as blank.
    """
    if is_text_answer(kind):
        if not isinstance(answer, TextAnswer):
            raise ValueError("text answer expected")
        if any(unicodedata.category(c) == "Cc" for c in answer.text):
            raise ValueError("control characters")
        return {"text": answer.text.strip()}
    if not isinstance(answer, ChoiceAnswer):
        raise ValueError("choice answer expected")
    if answer.choice != "" and answer.choice not in options:
        raise ValueError("unknown option")
    return {"choice": answer.choice}


def _questions(
    db: Cursor, attempt: dict[str, Any], question_ids: list[UUID]
) -> dict[UUID, dict[str, Any]]:
    db.execute(
        """SELECT q.id, g.type::text AS type, g.options, s.section_no
        FROM questions q
        JOIN question_groups g ON g.id = q.group_id
        JOIN sections s ON s.id = g.section_id
        WHERE q.id = ANY(%s) AND s.test_id = %s AND s.section_no = ANY(%s)""",
        (question_ids, attempt["test_id"], attempt["section_nos"]),
    )
    return {row["id"]: row for row in db.fetchall()}


def save_answers(
    db: Cursor,
    user_id: UUID,
    attempt_id: UUID,
    items: Sequence[tuple[UUID, Answer]],
    now: datetime,
) -> list[dict[str, Any]]:
    attempt = owned_attempt(db, user_id, attempt_id)
    if attempt["status"] != "in_progress":
        raise ApiError(409, ErrorCode.ATTEMPT_ALREADY_SUBMITTED)
    ids = [question_id for question_id, _ in items]
    questions = _questions(db, attempt, ids)
    editable = modes.editable_sections(db, attempt, now)

    seen: set[UUID] = set()
    failures: list[ItemFailure] = []
    valid: list[tuple[UUID, dict[str, str]]] = []
    for question_id, answer in items:
        question = questions.get(question_id)
        if question is None or question_id in seen:
            failures.append(ItemFailure(question_id, ErrorCode.INVALID_ANSWER_PAYLOAD))
            continue
        seen.add(question_id)
        if not editable(question["section_no"]):
            failures.append(ItemFailure(question_id, ErrorCode.ANSWER_NOT_EDITABLE))
            continue
        options = {option["key"] for option in question["options"] or []}
        try:
            valid.append((question_id, normalize_response(question["type"], options, answer)))
        except ValueError:
            failures.append(ItemFailure(question_id, ErrorCode.INVALID_ANSWER_PAYLOAD))
    if failures:
        if all(f.code == ErrorCode.ANSWER_NOT_EDITABLE for f in failures):
            raise ApiError(409, ErrorCode.ANSWER_NOT_EDITABLE, failures)
        raise ApiError(422, ErrorCode.INVALID_ANSWER_PAYLOAD, failures)

    saved = []
    for question_id, response in valid:
        # An identical re-save keeps the original saved_at (idempotent retries).
        db.execute(
            """INSERT INTO answers (attempt_id, question_id, response, saved_at)
            VALUES (%s, %s, %s::jsonb, %s)
            ON CONFLICT (attempt_id, question_id) DO UPDATE SET
              response = EXCLUDED.response,
              saved_at = CASE WHEN answers.response = EXCLUDED.response
                         THEN answers.saved_at ELSE EXCLUDED.saved_at END,
              updated_at = EXCLUDED.saved_at
            RETURNING question_id, response, saved_at""",
            (attempt_id, question_id, json.dumps(response), now),
        )
        row = db.fetchone()
        if row is None:
            raise RuntimeError("answer upsert returned no row")
        saved.append(row)
    return saved
