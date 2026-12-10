"""Listening HTTP payloads. Private marking fields belong only in submitted results."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from listening_core.schemas.answers import ChoiceAnswer, TextAnswer
from listening_core.schemas.feedback import ErrorTag, Explanation
from listening_core.schemas.grading import GradeResult
from listening_core.schemas.question_bank import Evidence, GroupPublic, QuestionType

Mode = Literal["exam", "practice"]
SectionNo = Annotated[int, Field(ge=1, le=4)]
Response = TextAnswer | ChoiceAnswer


class Credentials(BaseModel):
    email: str
    password: str


class Registration(Credentials):
    display_name: str


class User(BaseModel):
    id: UUID
    email: str
    display_name: str
    role: Literal["learner", "admin"]


class Token(BaseModel):
    access_token: str


class CatalogItem(BaseModel):
    id: UUID
    title: str
    section_count: int
    question_types: list[QuestionType]


class SectionInfo(BaseModel):
    section_no: SectionNo
    instructions: str


class TestDetail(CatalogItem):
    sections: list[SectionInfo]


class StartAttempt(BaseModel):
    test_id: UUID
    mode: Mode
    section_nos: list[SectionNo] | None = None


class AnswerUpsert(BaseModel):
    response: Response


class SavedAnswer(AnswerUpsert):
    question_id: UUID


class BatchAnswerUpsert(BaseModel):
    answers: list[SavedAnswer] = Field(max_length=40)


class AttemptSection(SectionInfo):
    groups: list[GroupPublic]
    started_at: datetime | None
    deadline_at: datetime | None


class AttemptState(BaseModel):
    id: UUID
    test_id: UUID
    mode: Mode
    status: Literal["in_progress", "submitted"]
    sections: list[AttemptSection]
    answers: list[SavedAnswer]


class SignedAudio(BaseModel):
    url: str
    expires_at: datetime


class SectionScore(BaseModel):
    section_no: SectionNo
    raw_score: int


class TypeAccuracy(BaseModel):
    question_type: QuestionType
    attempted: int
    correct: int


class QuestionResult(GradeResult):
    response: Response | None
    correct_answer: str
    evidence: Evidence


class SubmitResult(BaseModel):
    raw_score: int
    band_estimate: float | None
    label: str
    section_scores: list[SectionScore]
    type_accuracy: list[TypeAccuracy]


class Result(SubmitResult):
    questions: list[QuestionResult]


class FeedbackItem(BaseModel):
    question_id: UUID
    explanation: Explanation | None


class Feedback(BaseModel):
    status: Literal["pending", "ready"]
    items: list[FeedbackItem]


class ProgressSummary(BaseModel):
    type_accuracy: list[TypeAccuracy]
    error_tags: dict[ErrorTag, int]


class Recommendation(BaseModel):
    question_type: QuestionType
    tip: str | None


class Reject(BaseModel):
    reject_reason: str


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorEnvelope(BaseModel):
    error: ErrorDetail
