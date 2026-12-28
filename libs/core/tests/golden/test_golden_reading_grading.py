"""Reading choice grading examples from the Rule Book (§R2 and §R7)."""

import re
from pathlib import Path
from typing import Literal
from uuid import UUID

import pytest
from pydantic import BaseModel, ConfigDict, TypeAdapter

from listening_core.grading import grade_attempt
from listening_core.schemas.answers import ChoiceAnswer
from listening_core.schemas.grading import ReasonCode
from listening_core.schemas.question_bank import (
    CHOICE_ANSWER_TYPES,
    LISTENING_TYPES,
    NOT_GIVEN_OPTION_KEYS,
    READING_TYPES,
    Option,
    Question,
    QuestionGroup,
    QuestionType,
    TextEvidence,
)

_RULEBOOK = Path(__file__).resolve().parents[4] / "docs/rulebook/reading/grading.md"


class ReadingChoiceCase(BaseModel):
    """Choice-only subset of the Listening golden format, with one key per slot."""

    model_config = ConfigDict(extra="forbid")

    id: str
    rule: str
    question_type: QuestionType
    word_limit: None
    accepted_answers: list[str]
    response: str | list[str | None] | None
    expected_reason: ReasonCode | list[ReasonCode]
    expected_correct: bool | list[bool]
    note: str
    options: tuple[str, ...] = ("A", "B", "C", "D")
    question_numbers: list[int] | None = None
    allow_reuse: bool = False


# As in grading_cases.yaml, the file uses the JSON subset of YAML 1.2.
CASES = TypeAdapter(list[ReadingChoiceCase]).validate_json(
    Path(__file__).with_name("reading_grading_cases.yaml").read_bytes()
)


def _slots[T](value: T | list[T]) -> list[T]:
    return value if isinstance(value, list) else [value]


def _evidence(key: str) -> TextEvidence:
    role: Literal["supports", "contradicts", "anchor"] = "supports"
    if key == "NOT_GIVEN":
        role = "anchor"
    elif key in {"FALSE", "NO"}:
        role = "contradicts"
    quote = "The library opens at noon."
    return TextEvidence(
        paragraph="A",
        start_char=0,
        end_char=len(quote),
        quote=quote,
        role=role,
    )


def _group(case: ReadingChoiceCase) -> QuestionGroup:
    numbers = case.question_numbers or list(range(1, len(case.accepted_answers) + 1))
    kind = case.question_type
    prompt_key = "statement" if kind in NOT_GIVEN_OPTION_KEYS else "item"
    questions = [
        Question(
            id=UUID(int=number),
            number=number,
            type=kind,
            prompt={prompt_key: f"Question {number}"},
            correct_answer=key,
            evidence=_evidence(key),
        )
        for number, key in zip(numbers, case.accepted_answers, strict=True)
    ]
    template = None
    if kind == QuestionType.SUMMARY_COMPLETION_BANK:
        template = " ".join(f"{{{{Q:{q.id}}}}}" for q in questions)
    return QuestionGroup(
        id=UUID(int=100),
        type=kind,
        instructions="Choose an option for each question.",
        word_limit=case.word_limit,
        options=[Option(key=key, text=f"Option {key}") for key in case.options],
        n_correct=None,
        allow_reuse=case.allow_reuse,
        image_key=None,
        template=template,
        questions=questions,
    )


@pytest.mark.parametrize("case", CASES, ids=lambda case: f"{case.id} ({case.rule})")
def test_reading_golden_grading(case: ReadingChoiceCase) -> None:
    group = _group(case)
    answers = {
        question.id: ChoiceAnswer(choice=response)
        for question, response in zip(group.questions, _slots(case.response), strict=True)
        if response is not None
    }
    grades = grade_attempt([group], answers)
    assert [grade.question_id for grade in grades] == [q.id for q in group.questions], case.note
    assert [grade.reason_code for grade in grades] == _slots(case.expected_reason), case.note
    assert [grade.is_correct for grade in grades] == _slots(case.expected_correct), case.note


def test_reading_golden_choice_coverage() -> None:
    rules = set(re.findall(r"(?m)^- \*\*(RD-GRD-\d+)\*\*", _RULEBOOK.read_text(encoding="utf-8")))
    assert len({case.id for case in CASES}) == len(CASES), "Duplicate Reading case ID"
    assert {case.rule for case in CASES} <= rules
    new_types = (READING_TYPES & CHOICE_ANSWER_TYPES) - LISTENING_TYPES
    assert {case.question_type for case in CASES} == new_types
    for kind in new_types:
        cases = [case for case in CASES if case.question_type == kind]
        assert len(cases) >= 3, kind
        reasons = {reason for case in cases for reason in _slots(case.expected_reason)}
        assert {ReasonCode.CORRECT, ReasonCode.WRONG, ReasonCode.BLANK} <= reasons, kind
