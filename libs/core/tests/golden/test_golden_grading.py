"""Golden cases for all Rule Book marking rules (MASTER_CONTEXT §8, §14)."""

import re
from collections import Counter
from pathlib import Path
from uuid import UUID

import pytest
from pydantic import BaseModel, ConfigDict, TypeAdapter

# Pytest adds apps/api to sys.path. The core mypy target does not.
from app.services.scoring import ScoredSlot, summarize  # type: ignore[import-not-found]
from listening_core.grading import grade_attempt
from listening_core.schemas.answers import ChoiceAnswer, TextAnswer
from listening_core.schemas.grading import GradeResult, ReasonCode
from listening_core.schemas.question_bank import (
    LABELLING_TYPES,
    Evidence,
    Option,
    Question,
    QuestionGroup,
    QuestionType,
    WordLimit,
    is_text_answer,
)

_RULEBOOK = Path(__file__).resolve().parents[4] / "docs/rulebook/grading.md"
_EVIDENCE = Evidence(start_s=0, end_s=1, quote="Synthetic test fixture.")
type Response = str | None
type Answer = ChoiceAnswer | TextAnswer


class ScoreExpectation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sections: list[int]
    question_types: list[QuestionType] | None = None
    raw_score: int
    band_estimate: float | None
    label: str
    section_scores: dict[int, int]
    type_counts: dict[QuestionType, tuple[int, int]]


class Case(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    rule: str
    question_type: QuestionType
    word_limit: WordLimit | None
    accepted_answers: list[str]
    response: Response | list[Response]
    expected_reason: ReasonCode | list[ReasonCode]
    expected_correct: bool | list[bool]
    note: str
    options: tuple[str, ...] = ("A", "B", "C", "D")
    question_numbers: list[int] | None = None
    allow_reuse: bool = False
    score: ScoreExpectation | None = None

    @property
    def label(self) -> str:
        return f"{self.id} ({self.rule})"


# JSON is valid YAML 1.2. This format keeps the fixture dependency-free.
_CASES = TypeAdapter(list[Case]).validate_json(
    Path(__file__).with_name("grading_cases.yaml").read_bytes()
)


def _values[T](value: T | list[T]) -> list[T]:
    return value if isinstance(value, list) else [value]


def _make_group(case: Case, kind: QuestionType, numbers: list[int]) -> QuestionGroup:
    is_text = is_text_answer(kind)
    if kind in (QuestionType.MCQ_MULTI, QuestionType.MATCHING):
        keys = case.accepted_answers
    else:
        assert len(case.accepted_answers) >= 1, case.label
        keys = [case.accepted_answers[0]] * len(numbers)

    return QuestionGroup(
        id=UUID(int=100 + numbers[0]),
        type=kind,
        instructions="Answer each question.",
        word_limit=case.word_limit if is_text else None,
        options=None
        if is_text
        else [Option(key=key, text=f"Option {key}") for key in case.options],
        n_correct=len(numbers) if kind == QuestionType.MCQ_MULTI else None,
        allow_reuse=case.allow_reuse,
        image_key="golden/diagram.png" if kind in LABELLING_TYPES else None,
        template=None,
        questions=[
            Question(
                id=UUID(int=number),
                number=number,
                type=kind,
                prompt={"label": f"Question {number}"},
                correct_answer=key,
                accepted_answers=case.accepted_answers if is_text else [],
                evidence=_EVIDENCE,
            )
            for number, key in zip(numbers, keys, strict=True)
        ],
    )


def _build_attempt(
    case: Case, responses: list[Response]
) -> tuple[list[QuestionGroup], dict[UUID, Answer]]:
    if case.score is None:
        numbers = case.question_numbers or list(range(1, len(responses) + 1))
        groups = [_make_group(case, case.question_type, numbers)]
    else:
        types = case.score.question_types or [case.question_type] * len(responses)
        groups = [_make_group(case, kind, [number]) for number, kind in enumerate(types, 1)]

    answers: dict[UUID, Answer] = {}
    questions = (question for group in groups for question in group.questions)
    for question, response in zip(questions, responses, strict=True):
        if response is not None:
            answers[question.id] = (
                TextAnswer(text=response)
                if is_text_answer(question.type)
                else ChoiceAnswer(choice=response)
            )
    return groups, answers


def _assert_score(
    expected: ScoreExpectation, groups: list[QuestionGroup], grades: list[GradeResult]
) -> None:
    questions = (question for group in groups for question in group.questions)
    scores = summarize(
        [
            ScoredSlot(grade.question_id, section, question.type, grade.is_correct)
            for question, section, grade in zip(questions, expected.sections, grades, strict=True)
        ]
    )
    assert scores == expected.model_dump(exclude={"sections", "question_types"})


@pytest.mark.parametrize("case", _CASES, ids=lambda case: case.label)
def test_golden_grading(case: Case) -> None:
    groups, answers = _build_attempt(case, _values(case.response))
    grades = grade_attempt(groups, answers)
    expected_ids = [question.id for group in groups for question in group.questions]
    assert [grade.question_id for grade in grades] == expected_ids, case.note
    assert [grade.reason_code for grade in grades] == _values(case.expected_reason), case.note
    assert [grade.is_correct for grade in grades] == _values(case.expected_correct), case.note

    if case.rule == "R-GRD-03":
        assert grade_attempt(groups, answers) == grades, case.note
    if case.score is not None:
        _assert_score(case.score, groups, grades)


def test_golden_cases_cover_every_grading_rule() -> None:
    rules = set(re.findall(r"(?m)^- \*\*(R-GRD-\d+)\*\*", _RULEBOOK.read_text(encoding="utf-8")))
    assert rules, "No grading rule definitions found in the Rule Book."

    counts = Counter(case.rule for case in _CASES)
    ids = Counter(case.id for case in _CASES)
    duplicates = sorted(case_id for case_id, count in ids.items() if count > 1)
    assert not duplicates, f"Duplicate golden case IDs: {duplicates}"
    assert len(_CASES) >= 200
    unknown = sorted(counts.keys() - rules)
    assert not unknown, f"Unknown grading rules: {unknown}"
    insufficient = {rule: counts[rule] for rule in sorted(rules) if counts[rule] < 3}
    assert not insufficient, f"Each Rule Book rule needs at least three cases: {insufficient}"
