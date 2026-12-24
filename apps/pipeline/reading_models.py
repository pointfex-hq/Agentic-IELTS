"""Reading generation contracts (§R8)."""

from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from listening_core.schemas.question_bank import Option, QuestionGroup, QuestionType, WordLimit
from listening_core.schemas.reading import ExamType, PassageText

MAX_RETRIES = 2


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Claim(_Strict):
    id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    kind: Literal["detail", "opinion", "cause", "comparison", "definition"]


class FactSheet(_Strict):
    claims: list[Claim] = Field(min_length=14, max_length=20)
    planned_absent: list[str] = Field(min_length=4, max_length=6)
    forbidden_terms: list[str] = Field(min_length=3, max_length=5)


class PassagePlan(_Strict):
    exam_type: ExamType
    topic: str
    genre: str
    blueprint_slice: list[dict[str, object]]
    word_target: tuple[int, int]


class PassageDraft(_Strict):
    texts: list[PassageText] = Field(min_length=1)


class DraftQuestion(_Strict):
    """A question before R-20 adds its answer and evidence. Assembly sets the number."""

    id: UUID
    number: None = None
    type: QuestionType
    prompt: dict[str, str]


class DraftGroup(_Strict):
    """A ``QuestionGroup`` whose questions have no answers or evidence yet (R-19)."""

    id: UUID
    type: QuestionType
    instructions: str
    word_limit: WordLimit | None
    options: list[Option] | None
    n_correct: int | None
    allow_reuse: bool
    image_key: str | None = None
    template: str | None
    questions: list[DraftQuestion]
    prompt_versions: dict[str, int]  # stored in questions.prompt_versions (§5)


class SolverValidation(_Strict):
    """Section-level routing data shared with the next generation attempt."""

    passed: bool
    feedback: list[str] = Field(default_factory=list)


class ReadingGenerationState(_Strict):
    module: Literal["reading"] = "reading"
    exam_type: ExamType
    section_no: int = Field(ge=1, le=3)
    topic: str = ""
    blueprint_slice: list[dict[str, object]] = Field(default_factory=list)
    plan: PassagePlan | None = None
    fact_sheet: FactSheet | None = None
    passage: PassageDraft | None = None
    groups: list[DraftGroup | QuestionGroup] = Field(default_factory=list)
    validation: SolverValidation | None = None
    retry_count: int = Field(default=0, ge=0, le=MAX_RETRIES)
    status: Literal["running", "validated", "needs_human", "failed"] = "running"
    cost_usd: Decimal = Decimal("0")
