"""Listening HTTP payloads. Private marking fields belong only in submitted results.

Every response model carries an ``examples`` entry so the frontend can mock the API
from ``docs/api/openapi.json`` (MASTER_CONTEXT §12).
"""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.errors import ErrorCode
from listening_core.schemas.answers import ChoiceAnswer, TextAnswer
from listening_core.schemas.feedback import ErrorTag, Explanation
from listening_core.schemas.grading import GradeResult
from listening_core.schemas.question_bank import Evidence, GroupPublic, QuestionType

Mode = Literal["exam", "practice"]
Module = Literal["listening", "reading"]
ExamType = Literal["academic", "general"]
SectionNo = Annotated[int, Field(ge=1, le=4)]
Response = TextAnswer | ChoiceAnswer


_USER_ID = "8f9d3a52-3c1e-4b47-9a0e-1f2b3c4d5e6f"
_TEST_ID = "2b6c1f0e-7d4a-4e1b-8c3d-5a6b7c8d9e0f"
_ATTEMPT_ID = "5e4d3c2b-1a09-4f8e-a7d6-c5b4a3928170"
_GROUP_ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
_QUESTION_ID = "c3d4e5f6-a7b8-4c9d-8e0f-1a2b3c4d5e6f"
_SAVED_AT = "2026-01-15T09:12:30Z"


def _example(value: dict[str, Any]) -> ConfigDict:
    return ConfigDict(json_schema_extra={"examples": [value]})


class Paragraph(BaseModel):
    label: str
    text: str


class PassageText(BaseModel):
    heading: str | None = None
    paragraphs: list[Paragraph]


class PassagePublic(BaseModel):
    """Public passage served during and after a Reading attempt (§R5).

    TODO(R-02): import from listening_core.schemas.reading once R-02 merges.
    """

    id: UUID
    section_no: int = Field(ge=1, le=3)
    title: str
    texts: list[PassageText]
    glossary: dict[str, str] | None = None


_SECTION_EXAMPLE: dict[str, Any] = {
    "section_no": 1,
    "instructions": "You will hear a conversation about booking a hotel room.",
    "started_at": "2026-01-15T09:00:00Z",
    "deadline_at": "2026-01-15T09:08:30Z",
    "passage": None,
    "groups": [
        {
            "id": _GROUP_ID,
            "type": "form_completion",
            "instructions": "Write NO MORE THAN TWO WORDS AND/OR A NUMBER for each answer.",
            "word_limit": {"max_words": 2, "allow_number": True},
            "options": None,
            "n_correct": None,
            "allow_reuse": False,
            "image_key": None,
            "template": None,
            "questions": [
                {
                    "id": _QUESTION_ID,
                    "number": 1,
                    "type": "form_completion",
                    "prompt": {"label": "Surname"},
                }
            ],
        }
    ],
}

_SCORES_EXAMPLE: dict[str, Any] = {
    "accuracy_percent": 77.5,
    "raw_score": 31,
    "band_estimate": 7.0,
    "label": "Estimated",
    "section_scores": [
        {"section_no": 1, "raw_score": 9},
        {"section_no": 2, "raw_score": 8},
        {"section_no": 3, "raw_score": 7},
        {"section_no": 4, "raw_score": 7},
    ],
    "type_accuracy": [{"question_type": "form_completion", "attempted": 10, "correct": 9}],
}


class Credentials(BaseModel):
    email: str
    password: str


class Registration(Credentials):
    display_name: str


class User(BaseModel):
    model_config = _example(
        {
            "id": _USER_ID,
            "email": "learner@example.com",
            "display_name": "Rahim",
            "role": "learner",
        }
    )

    id: UUID
    email: str
    display_name: str
    role: Literal["learner", "admin"]


class Token(BaseModel):
    model_config = _example({"access_token": "eyJhbGciOiJIUzI1NiJ9.example.signature"})

    access_token: str


class CatalogItem(BaseModel):
    model_config = _example(
        {
            "id": _TEST_ID,
            "title": "Practice Test 1",
            "module": "listening",
            "exam_type": None,
            "section_count": 4,
            "question_types": ["form_completion", "mcq_single", "map_labelling"],
        }
    )

    id: UUID
    title: str
    module: Module = "listening"
    exam_type: ExamType | None = None
    section_count: int
    question_types: list[QuestionType]


class SectionBase(BaseModel):
    section_no: SectionNo
    instructions: str


class SectionInfo(SectionBase):
    title: str | None = None
    n_questions: int = 0
    question_types: list[QuestionType] = Field(default_factory=list)


class TestDetail(CatalogItem):
    model_config = _example(
        {
            "id": _TEST_ID,
            "title": "Practice Test 1",
            "module": "listening",
            "exam_type": None,
            "section_count": 4,
            "question_types": ["form_completion", "mcq_single", "map_labelling"],
            "sections": [
                {
                    "section_no": n,
                    "instructions": f"Section {n} instructions.",
                    "title": None,
                    "n_questions": 10,
                    "question_types": ["form_completion", "mcq_single"],
                }
                for n in range(1, 5)
            ],
        }
    )

    sections: list[SectionInfo]


class StartAttempt(BaseModel):
    test_id: UUID
    mode: Mode
    section_nos: list[SectionNo] | None = None


class AnswerUpsert(BaseModel):
    response: Response


class AnswerItem(AnswerUpsert):
    question_id: UUID


class SavedAnswer(AnswerItem):
    model_config = _example(
        {"question_id": _QUESTION_ID, "response": {"text": "Greenwood"}, "saved_at": _SAVED_AT}
    )

    saved_at: datetime


class BatchAnswerUpsert(BaseModel):
    answers: list[AnswerItem] = Field(min_length=1, max_length=40)


class AttemptSection(SectionBase):
    model_config = _example(_SECTION_EXAMPLE)

    passage: PassagePublic | None = None
    groups: list[GroupPublic]
    started_at: datetime | None
    deadline_at: datetime | None


class AttemptState(BaseModel):
    model_config = _example(
        {
            "id": _ATTEMPT_ID,
            "test_id": _TEST_ID,
            "module": "listening",
            "exam_type": None,
            "mode": "exam",
            "status": "in_progress",
            "current_section": 1,
            "deadline_at": None,
            "server_now": _SAVED_AT,
            "sections": [_SECTION_EXAMPLE],
            "answers": [
                {
                    "question_id": _QUESTION_ID,
                    "response": {"text": "Greenwood"},
                    "saved_at": _SAVED_AT,
                }
            ],
        }
    )

    id: UUID
    test_id: UUID
    module: Module = "listening"
    exam_type: ExamType | None = None
    mode: Mode
    status: Literal["in_progress", "submitted"]
    current_section: SectionNo | None
    deadline_at: datetime | None = None
    server_now: datetime
    sections: list[AttemptSection]
    answers: list[SavedAnswer]


class SignedAudio(BaseModel):
    model_config = _example(
        {
            "url": "https://audio.example/section-1.mp3?expires=1768468800&sig=abc123",
            "expires_at": "2026-01-15T09:15:00Z",
        }
    )

    url: str
    expires_at: datetime


class AdminAudioUpload(BaseModel):
    """The ``audios`` row created by ``POST /admin/audio``, so the caller can link it."""

    model_config = _example(
        {
            "id": "7c6b5a49-3827-4615-a4b3-c2d1e0f9a8b7",
            "storage_key": "audio/7c6b5a49-3827-4615-a4b3-c2d1e0f9a8b7.mp3",
        }
    )

    id: UUID
    storage_key: str


class SectionScore(BaseModel):
    section_no: SectionNo
    raw_score: int


class TypeAccuracy(BaseModel):
    question_type: QuestionType
    attempted: int
    correct: int


class QuestionResult(GradeResult):
    response: Response | None
    correct_answer: str | list[str]
    evidence: Evidence


class SubmitResult(BaseModel):
    accuracy_percent: float = Field(ge=0, le=100)
    model_config = _example(_SCORES_EXAMPLE)

    raw_score: int
    band_estimate: float | None
    label: str
    section_scores: list[SectionScore]
    type_accuracy: list[TypeAccuracy]


class Result(SubmitResult):
    model_config = _example(
        {
            **_SCORES_EXAMPLE,
            "questions": [
                {
                    "question_id": _QUESTION_ID,
                    "is_correct": False,
                    "reason_code": "spelling_near_miss",
                    "matched_answer": None,
                    "response": {"text": "Grenwood"},
                    "correct_answer": "Greenwood",
                    "evidence": {
                        "start_s": 41.2,
                        "end_s": 44.8,
                        "quote": "It's Greenwood, G-R-E-E-N-W-O-O-D.",
                    },
                }
            ],
        }
    )

    questions: list[QuestionResult]


class FeedbackItem(BaseModel):
    question_id: UUID
    explanation: Explanation | None


class Feedback(BaseModel):
    model_config = _example(
        {"status": "pending", "items": [{"question_id": _QUESTION_ID, "explanation": None}]}
    )

    status: Literal["pending", "ready"]
    items: list[FeedbackItem]


class TranscriptLine(BaseModel):
    """One transcript turn (§6 ``Segment`` without word timings)."""

    start_s: float
    end_s: float
    speaker: str
    text: str


class SectionTranscript(BaseModel):
    """The full transcript of one section of a submitted attempt (§4, §7)."""

    model_config = _example(
        {
            "section_no": 1,
            "segments": [
                {
                    "start_s": 12.0,
                    "end_s": 18.5,
                    "speaker": "Receptionist",
                    "text": "The hotel is called the Greenfield, that's G-R-E-E-N-F-I-E-L-D.",
                }
            ],
        }
    )

    section_no: SectionNo
    segments: list[TranscriptLine]


class AttemptSummary(BaseModel):
    id: UUID
    mode: Mode
    raw_score: int
    band_estimate: float | None
    submitted_at: datetime


class ProgressSummary(BaseModel):
    """Learner progress (L-31). Empty lists for a learner with no submitted attempts."""

    model_config = _example(
        {
            "type_accuracy": [
                {"question_type": "mcq_single", "attempted": 20, "correct": 11},
            ],
            "recent_type_accuracy": [
                {"question_type": "mcq_single", "attempted": 10, "correct": 6},
            ],
            "error_tags": {"spelling": 4, "distractor_trap": 3},
            "history": [
                {
                    "id": _ATTEMPT_ID,
                    "mode": "exam",
                    "raw_score": 31,
                    "band_estimate": 7.0,
                    "submitted_at": "2026-01-15T09:40:00Z",
                }
            ],
            "weakest_types": ["mcq_single"],
        }
    )

    type_accuracy: list[TypeAccuracy]
    recent_type_accuracy: list[TypeAccuracy] = Field(
        description="Accuracy by type over the last five submitted attempts."
    )
    error_tags: dict[ErrorTag, int]
    history: list[AttemptSummary]
    weakest_types: list[QuestionType] = Field(
        description="Weakest first; only types with at least 10 answered questions."
    )


RecommendationReason = Literal["weakest_type", "least_practiced"]


class Recommendation(BaseModel):
    """One practice set (a single section of a published test) the learner has not attempted
    yet, chosen by code (§11). All recommendations of one response share ``question_type``,
    ``reason`` and ``tip``."""

    model_config = _example(
        {
            "test_id": _TEST_ID,
            "section_no": 3,
            "question_type": "mcq_single",
            "question_types": ["mcq_single", "matching"],
            "reason": "weakest_type",
            "tip": "Read all options before the audio starts. Listen for the speaker "
            "correcting themselves.",
        }
    )

    test_id: UUID
    section_no: SectionNo
    question_type: QuestionType = Field(description="The type this set is recommended for.")
    question_types: list[QuestionType] = Field(
        description="Every question type in the set, in question order."
    )
    reason: RecommendationReason = Field(
        description="weakest_type: lowest accuracy among types with at least 10 answers. "
        "least_practiced: no type has 10 answers yet, so the type with the fewest."
    )
    tip: str | None


class ItemError(BaseModel):
    question_id: UUID
    code: ErrorCode


class ErrorDetail(BaseModel):
    code: ErrorCode
    message: str
    items: list[ItemError] | None = Field(
        default=None, description="Per-item failures of a batch request."
    )


class ErrorEnvelope(BaseModel):
    error: ErrorDetail
