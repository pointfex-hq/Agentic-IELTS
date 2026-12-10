"""Deterministic totals over one grade per Listening question slot (§8)."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict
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
