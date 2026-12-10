# ruff: noqa: E501
"""Deterministic totals over one grade per Listening question slot (§8)."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, TypedDict
from uuid import UUID

from listening_core.schemas.question_bank import QuestionType


class Band(TypedDict):
    band: float | None
    label: str


BANDS: list[tuple[int, int, float | None]] = json.loads(
    Path(__file__).with_name("band_table.json").read_text()
)


def band_for(raw: int, question_count: int) -> Band:
    if not 0 <= raw <= question_count <= 40:
        raise ValueError("invalid Listening score")
    if question_count != 40:
        return {"band": None, "label": "Partial attempt: raw score only"}
    band = next(value for low, high, value in BANDS if low <= raw <= high)
    return {
        "band": band,
        "label": "Estimated" if band is not None else "Below Band 4 (no estimate)",
    }


@dataclass(frozen=True)
class ScoredSlot:
    question_id: UUID
    section_no: int
    question_type: QuestionType
    is_correct: bool


class Scores(TypedDict):
    raw_score: int
    band_estimate: float | None
    label: str
    section_scores: dict[int, int]
    type_counts: dict[QuestionType, tuple[int, int]]


def summarize(slots: list[ScoredSlot]) -> Scores:
    if len({slot.question_id for slot in slots}) != len(slots):
        raise ValueError("duplicate grade")
    raw = sum(slot.is_correct for slot in slots)
    band = band_for(raw, len(slots))
    sections: dict[int, int] = {}
    counts: dict[QuestionType, tuple[int, int]] = {}
    for slot in slots:
        sections[slot.section_no] = sections.get(slot.section_no, 0) + slot.is_correct
        attempted, correct = counts.get(slot.question_type, (0, 0))
        counts[slot.question_type] = (attempted + 1, correct + slot.is_correct)
    return {
        "raw_score": raw,
        "band_estimate": band["band"],
        "label": band["label"],
        "section_scores": sections,
        "type_counts": counts,
    }


class SubmitCursor(Protocol):
    def execute(self, query: str, params: tuple[object, ...]) -> object: ...
    def fetchone(self) -> dict[str, Any] | None: ...
    def fetchall(self) -> list[dict[str, Any]]: ...


class GradedSlot(TypedDict):
    question_id: UUID
    is_correct: bool
    reason_code: str


def submit_locked(
    db: SubmitCursor,
    user_id: UUID,
    attempt_id: UUID,
    grade: Callable[[list[dict[str, Any]]], list[GradedSlot]],
) -> tuple[dict[str, Any], bool]:
    """Call in a transaction. Enqueue feedback only after a successful new commit."""
    db.execute("SELECT * FROM attempts WHERE id=%s FOR UPDATE", (attempt_id,))
    attempt = db.fetchone()
    if attempt is None:
        raise LookupError("attempt_not_found")
    if attempt["user_id"] != user_id:
        raise PermissionError("forbidden")
    if attempt["status"] == "submitted":
        return attempt, False
    db.execute(
        """SELECT q.id AS question_id,q.number,q.prompt,q.correct_answer,q.accepted_answers,
        g.id AS group_id,g.type,g.word_limit,g.options,g.n_correct,s.section_no,a.response
        FROM sections s JOIN question_groups g ON g.section_id=s.id
        JOIN questions q ON q.group_id=g.id
        LEFT JOIN answers a ON a.question_id=q.id AND a.attempt_id=%s
        WHERE s.test_id=%s AND s.section_no=ANY(%s) ORDER BY q.number""",
        (attempt_id, attempt["test_id"], attempt["section_nos"]),
    )
    questions = db.fetchall()
    grades = grade(questions)
    by_id = {item["question_id"]: item for item in grades}
    if len(by_id) != len(grades) or set(by_id) != {row["question_id"] for row in questions}:
        raise ValueError("expected exactly one grade per question")
    slots = []
    for question in questions:
        item = by_id[question["question_id"]]
        slots.append(
            ScoredSlot(
                item["question_id"],
                question["section_no"],
                QuestionType(question["type"]),
                item["is_correct"],
            )
        )
        db.execute(
            """INSERT INTO answers(attempt_id,question_id,response,saved_at,is_correct,reason_code)
            VALUES (%s,%s,%s::jsonb,now(),%s,%s) ON CONFLICT (attempt_id,question_id)
            DO UPDATE SET is_correct=excluded.is_correct,reason_code=excluded.reason_code,updated_at=now()""",
            (
                attempt_id,
                item["question_id"],
                json.dumps(question["response"]),
                item["is_correct"],
                item["reason_code"],
            ),
        )
    totals = summarize(slots)
    db.execute(
        """UPDATE attempts SET status='submitted',submitted_at=now(),updated_at=now(),
        raw_score=%s,band_estimate=%s,section_scores=%s::jsonb WHERE id=%s RETURNING *""",
        (
            totals["raw_score"],
            totals["band_estimate"],
            json.dumps(totals["section_scores"]),
            attempt_id,
        ),
    )
    row = db.fetchone()
    assert row is not None
    return row, True
