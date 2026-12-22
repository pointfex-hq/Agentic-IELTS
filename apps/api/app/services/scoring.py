"""Deterministic totals over one grade per Listening or Reading question slot (§8, §R7)."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypedDict
from uuid import UUID

from app.deps import Cursor
from app.errors import ApiError, ErrorCode
from app.schemas.http import QuestionResult, Result, SectionScore, TypeAccuracy
from app.services.bands import band_for as lookup_band
from app.services.sessions import owned_attempt
from listening_core.grading import grade_attempt
from listening_core.schemas.answers import ChoiceAnswer, TextAnswer
from listening_core.schemas.question_bank import QuestionGroup, QuestionType

_PLACEHOLDER_AUDIO_EVIDENCE = {"start_s": 0.0, "end_s": 1.0, "quote": "placeholder"}


class Band(TypedDict):
    band: float | None
    label: str


def band_for(
    raw: int,
    question_count: int,
    *,
    module: str = "listening",
    exam_type: str | None = None,
) -> Band:
    # TODO(R-08): delegate to R-08 scoring helper if its signature differs once merged.
    if not 0 <= raw <= question_count <= 40:
        raise ValueError(f"invalid {module} score")
    if question_count != 40:
        return {"band": None, "label": "Partial attempt: raw score only"}
    result = lookup_band(module, exam_type, raw)
    return {"band": result.band, "label": result.label}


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


def summarize(
    slots: list[ScoredSlot],
    *,
    module: str = "listening",
    exam_type: str | None = None,
) -> Scores:
    if len({slot.question_id for slot in slots}) != len(slots):
        raise ValueError("duplicate grade")
    raw = sum(slot.is_correct for slot in slots)
    band = band_for(raw, len(slots), module=module, exam_type=exam_type)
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


class GradedSlot(TypedDict):
    question_id: UUID
    is_correct: bool
    reason_code: str


Grader = Callable[[list[dict[str, Any]]], list[GradedSlot]]


def _question_for_grading(question_data: dict[str, Any], group_type: str) -> dict[str, Any]:
    """Adapt Reading TextEvidence rows until R-02/R-07 land in ``libs/core``.

    TODO(R-07): remove placeholder evidence swap once R-02 and R-07 merge.
    """
    payload = {**question_data, "type": group_type}
    evidence = payload.get("evidence")
    if isinstance(evidence, dict) and "paragraph" in evidence:
        payload["evidence"] = _PLACEHOLDER_AUDIO_EVIDENCE
    return payload


def grade_rows(rows: list[dict[str, Any]]) -> list[GradedSlot]:
    groups: dict[UUID, dict[str, Any]] = {}
    answers = {}
    for row in rows:
        group = groups.setdefault(row["group_id"], {**row["group_data"], "questions": []})
        group["questions"].append(_question_for_grading(row["question_data"], group["type"]))
        if row["response"] is not None:
            value = row["response"]
            answers[row["question_id"]] = (
                TextAnswer.model_validate(value)
                if "text" in value
                else ChoiceAnswer.model_validate(value)
            )
    grades = grade_attempt([QuestionGroup.model_validate(g) for g in groups.values()], answers)
    return [
        GradedSlot(question_id=g.question_id, is_correct=g.is_correct, reason_code=g.reason_code)
        for g in grades
    ]


def submit_locked(
    db: Cursor,
    user_id: UUID,
    attempt_id: UUID,
    grade: Callable[[list[dict[str, Any]]], list[GradedSlot]],
) -> tuple[dict[str, Any], bool]:
    """Call in a transaction. Enqueue feedback only after a successful new commit."""
    attempt = owned_attempt(db, user_id, attempt_id)
    if attempt["status"] == "submitted":
        return attempt, False
    db.execute(
        """SELECT q.id AS question_id,q.number,q.prompt,q.correct_answer,q.accepted_answers,
        g.id AS group_id,g.type,s.section_no,a.response,
        to_jsonb(g)-ARRAY['section_id','position','created_at','updated_at'] AS group_data,
        to_jsonb(q)-ARRAY['group_id','test_id','created_at','updated_at','validation',
        'prompt_versions','reject_reason'] AS question_data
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
            DO UPDATE SET is_correct=excluded.is_correct,reason_code=excluded.reason_code,
            updated_at=now()""",
            (
                attempt_id,
                item["question_id"],
                json.dumps(question["response"]),
                item["is_correct"],
                item["reason_code"],
            ),
        )
    totals = summarize(slots, module=attempt["module"], exam_type=attempt["exam_type"])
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
    if row is None:
        raise RuntimeError("locked attempt disappeared during submission")
    return row, True


def stored_result(db: Cursor, user_id: UUID, attempt_id: UUID) -> Result:
    attempt = owned_attempt(db, user_id, attempt_id)
    if attempt["status"] != "submitted":
        raise ApiError(409, ErrorCode.ATTEMPT_NOT_SUBMITTED)
    db.execute(
        """SELECT a.question_id,a.response,a.is_correct,a.reason_code,
        q.correct_answer,q.evidence,g.type,s.section_no FROM answers a
        JOIN questions q ON q.id=a.question_id JOIN question_groups g ON g.id=q.group_id
        JOIN sections s ON s.id=g.section_id WHERE a.attempt_id=%s ORDER BY q.number""",
        (attempt_id,),
    )
    rows = db.fetchall()
    totals = summarize(
        [
            ScoredSlot(r["question_id"], r["section_no"], QuestionType(r["type"]), r["is_correct"])
            for r in rows
        ],
        module=attempt["module"],
        exam_type=attempt["exam_type"],
    )
    return Result(
        module=attempt["module"],
        exam_type=attempt["exam_type"],
        raw_score=totals["raw_score"],
        band_estimate=totals["band_estimate"],
        label=totals["label"],
        accuracy_percent=(100 * totals["raw_score"] / len(rows) if rows else 0),
        section_scores=[
            SectionScore(section_no=n, raw_score=v) for n, v in totals["section_scores"].items()
        ],
        type_accuracy=[
            TypeAccuracy(question_type=t, attempted=a, correct=c)
            for t, (a, c) in totals["type_counts"].items()
        ],
        questions=[
            QuestionResult(
                question_id=row["question_id"],
                response=row["response"],
                is_correct=row["is_correct"],
                reason_code=row["reason_code"],
                correct_answer=row["correct_answer"],
                evidence=row["evidence"],
                matched_answer=None,
            )
            for row in rows
        ],
    )
