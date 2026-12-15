"""Pydantic v2 schemas for golden datasets, eval metrics, and regression reports (L-44)."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from listening_core.schemas.feedback import ErrorTag, Explanation
from listening_core.schemas.grading import ReasonCode
from listening_core.schemas.question_bank import Evidence, Option, QuestionType, WordLimit


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------- datasets


class TranscriptTurn(_Strict):
    """One turn in a synthetic evaluation transcript."""

    start_s: float
    end_s: float
    speaker: str
    text: str


ValidatorLabel = Literal["good", "bad"]
ValidatorDefectType = Literal[
    "wrong_key",
    "ambiguous",
    "leaked_wording",
    "missing_evidence",
]


class FakeSolverHint(_Strict):
    """Deterministic stub output for ``--fake`` mode simulating an honest blind solver."""

    answer: str
    confidence: float = Field(ge=0.0, le=1.0, default=0.95)
    ambiguous: bool = False
    ambiguity_reason: str | None = None


class ValidatorCase(_Strict):
    """One labelled validator evaluation case (transcript + question + key + label)."""

    id: str
    synthetic: bool = True
    section_no: int = Field(ge=1, le=4)
    question_type: QuestionType
    instructions: str
    word_limit: WordLimit | None = None
    options: list[Option] | None = None
    prompt: dict[str, Any]
    correct_answer: str
    accepted_answers: list[str] = Field(default_factory=list)
    evidence: Evidence
    transcript: list[TranscriptTurn]
    label: ValidatorLabel
    defect_type: ValidatorDefectType | None = None
    note: str
    fake_solver: FakeSolverHint

    @model_validator(mode="after")
    def _validate_label_and_defect(self) -> "ValidatorCase":
        if self.label == "good" and self.defect_type is not None:
            raise ValueError(f"{self.id}: good cases must have defect_type=None")
        if self.label == "bad" and self.defect_type is None:
            raise ValueError(f"{self.id}: bad cases must specify defect_type")
        return self


ExplainerLang = Literal["en", "bn"]


class ExplainerCase(_Strict):
    """One labelled explainer evaluation case (question + wrong/blank answer + transcript)."""

    id: str
    synthetic: bool = True
    lang: ExplainerLang = "en"
    question_type: QuestionType
    instructions: str
    word_limit: WordLimit | None = None
    options: list[Option] | None = None
    prompt: dict[str, Any]
    learner_answer: str | None
    correct_answer: str
    accepted_answers: list[str] = Field(default_factory=list)
    evidence: Evidence
    distractor_note: str | None = None
    reason_code: ReasonCode
    expected_tag: ErrorTag | None = None
    transcript: list[TranscriptTurn]
    note: str
    fake_explanation: Explanation


# --------------------------------------------------------------------------- results & metrics


class ValidatorCaseFailure(_Strict):
    case_id: str
    label: ValidatorLabel
    defect_type: ValidatorDefectType | None
    expected_rejected: bool
    actual_rejected: bool
    reject_codes: list[str]
    detail: str


class DefectRecall(_Strict):
    total: int
    caught: int
    recall: float


class ValidatorMetrics(_Strict):
    total: int
    good_count: int
    bad_count: int
    tp: int  # bad question rejected
    fp: int  # good question rejected
    tn: int  # good question accepted
    fn: int  # bad question accepted
    precision: float  # tp / (tp + fp)
    recall: float  # tp / (tp + fn)
    false_reject_rate: float  # fp / good_count
    by_defect: dict[ValidatorDefectType, DefectRecall]
    prompt_version: str
    failures: list[ValidatorCaseFailure]


class JudgeVerdict(_Strict):
    """Optional structured LLM-judge verdict for one explainer output (off by default)."""

    faithful: bool
    helpful: bool
    score: float = Field(ge=0.0, le=1.0)
    reason: str


class ExplainerCaseFailure(_Strict):
    case_id: str
    question_type: QuestionType
    reason_code: ReasonCode
    lang: ExplainerLang
    failed_checks: list[str]
    detail: str


class ExplainerMetrics(_Strict):
    total: int
    passed: int
    failed: int
    pass_rate: float
    check_pass_rates: dict[str, float]
    prompt_version: str
    llm_judge_enabled: bool = False
    llm_judge_avg_score: float | None = None
    llm_judge_pass_rate: float | None = None
    failures: list[ExplainerCaseFailure]


# --------------------------------------------------------------------------- baseline & report


class BaselineMetrics(_Strict):
    validator_precision: float = Field(ge=0.0, le=1.0)
    validator_recall: float = Field(ge=0.0, le=1.0)
    validator_false_reject_rate: float = Field(ge=0.0, le=1.0)
    explainer_pass_rate: float = Field(ge=0.0, le=1.0)


class BaselineThresholds(_Strict):
    max_precision_drop: float = Field(ge=0.0, le=1.0, default=0.02)
    max_recall_drop: float = Field(ge=0.0, le=1.0, default=0.02)
    max_false_reject_increase: float = Field(ge=0.0, le=1.0, default=0.02)
    max_explainer_pass_rate_drop: float = Field(ge=0.0, le=1.0, default=0.02)


class EvalBaseline(_Strict):
    description: str
    mode: Literal["fake", "live"] = "fake"
    metrics: BaselineMetrics
    thresholds: BaselineThresholds = Field(default_factory=BaselineThresholds)


class Regression(_Strict):
    metric: str
    baseline: float
    current: float
    delta: float
    threshold: float
    message: str


class EvalReport(_Strict):
    mode: Literal["fake", "live"]
    validator: ValidatorMetrics
    explainer: ExplainerMetrics
    synthetic_validator_cases: int
    synthetic_explainer_cases: int
    baseline_passed: bool | None = None
    regressions: list[Regression] = Field(default_factory=list)
    deltas: dict[str, float] = Field(default_factory=dict)
