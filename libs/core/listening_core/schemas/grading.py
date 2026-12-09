"""Grading result schema (MASTER_CONTEXT §6, §8)."""

from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ReasonCode(StrEnum):
    CORRECT = "correct"
    BLANK = "blank"
    WRONG = "wrong"
    SPELLING_NEAR_MISS = "spelling_near_miss"
    PLURAL_MISMATCH = "plural_mismatch"
    EXCEEDS_WORD_LIMIT = "exceeds_word_limit"
    INVALID_OPTION = "invalid_option"


class GradeResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_id: UUID
    is_correct: bool
    reason_code: ReasonCode
    matched_answer: str | None
